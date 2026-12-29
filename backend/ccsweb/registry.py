"""Adapter registry.

Owns the set of configured adapters, merges their listings into one timeline,
and applies the rules that are the whole point of this app:

* Subagent runs are hidden from the default listing and attached to their
  parent instead.
* A session is addressed globally as ``<source>:<native-id>``, because native
  ids only need to be unique within their own tool.
* One broken source never takes down the listing.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from ccsweb.archive import Archive
from ccsweb.config import Settings, get_settings
from ccsweb.index import SessionIndex
from ccsweb.models import SessionDetail, SessionSummary
from ccsweb.peers import Peer, PeerUnavailable, load_peers, split_peer_id
from ccsweb.sources.base import SourceAdapter
from ccsweb.sources.claude import ClaudeAdapter
from ccsweb.sources.codex import CodexAdapter
from ccsweb.sources.gemini import GeminiAdapter
from ccsweb.sources.kilocode import KilocodeAdapter
from ccsweb.sources.opencode import OpenCodeAdapter

SEPARATOR = ":"

logger = logging.getLogger(__name__)


@dataclass
class SourceStatus:
    """What the UI shows in the sources sidebar."""

    id: str
    display_name: str
    available: bool
    root: str
    session_count: int = 0
    error: str | None = None


@dataclass
class Registry:
    adapters: dict[str, SourceAdapter] = field(default_factory=dict)
    peers: list[Peer] = field(default_factory=list)
    #: Listings come from the index, which the indexer keeps current in the
    #: background; a source is read on the request path only if never seen.
    index: SessionIndex = field(default_factory=lambda: SessionIndex(None))
    #: CCS's own copies. Chats a tool has since deleted are served from here.
    archive: Archive | None = None
    #: Which of the given rows are private (fleet chats, see ccsweb.private).
    #: Private chats are never indexed, listed, served, backed up or searched.
    private: Callable[[list[SessionSummary]], set[str]] | None = None
    #: Changes whenever what is private may have changed (rules, T3 Code's threads),
    #: so an unchanged source is still read again to drop newly private chats.
    privacy_version: Callable[[], Hashable] | None = None
    _hidden: set[str] = field(default_factory=set, init=False, repr=False)
    _locks: dict[str, threading.Lock] = field(default_factory=dict, init=False, repr=False)
    _guard: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    #: Per source: the change token of the last read, and when it was last read.
    _seen: dict[str, Hashable] = field(default_factory=dict, init=False, repr=False)
    _read_at: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    #: An unchanged source is still read this often, in case a change slipped past
    #: its stamp (a file rewritten within one clock tick, say).
    full_check_seconds: float = 1800.0

    #: How long a hub must stay unreachable before its fallback machines are polled.
    fallback_after: float = 900.0

    def __post_init__(self) -> None:
        for peer in self.peers:
            self.wire(peer)
        # Caches an adapter writes to disk leave private chats out, like everything else.
        for adapter in self.adapters.values():
            cache = getattr(adapter, "scan_cache", None)
            if cache is not None:
                cache.private = lambda rows: self.private(rows) if self.private else set()

    def wire(self, peer: Peer) -> None:
        """Hand ``peer``'s polling to its hub while that hub answers."""
        if peer.fallback_via:
            peer.suppressed = lambda peer=peer: not self._hub_down(peer.fallback_via)

    def _hub_down(self, name: str) -> bool:
        hub = next((p for p in self.peers if p.name == name), None)
        if hub is None or not hub.enabled:
            return True
        if hub.unreachable_since is None:
            return False  # answering, or not asked yet: wait for it
        return time.monotonic() - hub.unreachable_since >= self.fallback_after

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> Registry:
        settings = settings or get_settings()
        adapters: list[SourceAdapter] = [
            ClaudeAdapter(settings.claude_root),
            OpenCodeAdapter(settings.opencode_root),
            GeminiAdapter(settings.gemini_root),
            KilocodeAdapter(settings.kilocode_root),
            CodexAdapter(
                settings.codex_root,
                scan_cache=settings.archive_root.parent / "codex-scans.json",
            ),
        ]
        return cls(
            adapters={a.source_id: a for a in adapters},
            peers=load_peers(settings.archive_root.parent / "peers.json"),
            index=SessionIndex(settings.archive_root.parent / "index.sqlite"),
            archive=Archive(settings.archive_root),
        )

    # ------------------------------------------------------------------ #

    def statuses(self) -> list[SourceStatus]:
        sessions = self.list_sessions(include_peers=False)
        result = []
        for adapter in self.adapters.values():
            available = adapter.is_available()
            result.append(
                SourceStatus(
                    id=adapter.source_id,
                    display_name=adapter.display_name,
                    available=available,
                    root=str(adapter.root),
                    session_count=sum(s.source == adapter.source_id for s in sessions),
                )
            )
        return result

    def public(self, rows: Iterable[SessionSummary]) -> list[SessionSummary]:
        """``rows`` without private chats; remembers which ids were private."""
        rows = list(rows)
        if self.private is None or not rows:
            return rows
        hidden = self.private(rows)
        if not hidden:
            return rows
        self._hidden |= hidden
        return [row for row in rows if row.id not in hidden]

    def is_private(self, global_id: str, detail: SessionSummary | None = None) -> bool:
        """Whether a chat is private, from what is known of it and its parents."""
        if self.private is None:
            return False
        if global_id in self._hidden:
            return True
        chain: list[SessionSummary] = [detail] if detail is not None else []
        current = global_id
        for _ in range(8):
            row = self.index.get(current) if current else None
            if row is None and current and self.archive is not None:
                row = self.archive.summaries().get(current)
            if row is None:
                break
            chain.append(row)
            if row.parent_session_id in self._hidden or row.fork_of in self._hidden:
                return True
            current = row.parent_session_id or row.fork_of or ""
        if detail is not None:
            parent = detail.parent_session_id or detail.fork_of
            if parent and parent in self._hidden:
                return True
        if not chain:
            return False
        hidden = self.private(chain)
        self._hidden |= hidden
        return global_id in hidden or (detail is not None and detail.id in hidden)

    def scan_source(self, source_id: str) -> list[SessionSummary]:
        """Read one source now, with global ids. The indexer's input."""
        result = []
        for session in self.adapters[source_id].list_sessions():
            session = session.model_copy(deep=True)
            session.id = make_global_id(source_id, session.id)
            if session.parent_session_id:
                session.parent_session_id = make_global_id(source_id, session.parent_session_id)
            if session.fork_of:
                session.fork_of = make_global_id(source_id, session.fork_of)
            result.append(session)
        return result

    def refresh_source(
        self, source_id: str, only_if_unknown: bool = False, force: bool = False
    ) -> list[str]:
        """Re-read one source into the index; returns the ids that changed.

        One read per source at a time: a request that needs a source the index
        has never seen waits for the indexer's read instead of starting another.
        A source whose stamp (file metadata only) and privacy state are unchanged
        is not read at all, unless ``force``.
        """
        with self._guard:
            lock = self._locks.setdefault(source_id, threading.Lock())
        scope = ("", source_id)
        with lock:
            if only_if_unknown and self.index.is_known(scope):
                return []
            adapter = self.adapters[source_id]
            token = self._token(adapter)
            if not force and self._unchanged(source_id, adapter, token):
                return []
            try:
                sessions = self.scan_source(source_id) if adapter.is_available() else []
            except Exception:  # noqa: BLE001 - one broken source must not stop the others
                logger.exception("Reading %s failed", source_id)
                self.index.mark_known(scope)  # keep its last rows; retry on the next change
                self._seen.pop(source_id, None)
                return []
            changed = self.index.replace(scope, self.public(sessions))
            # The token was taken before reading: a write during the read shows next time.
            self._seen[source_id] = token
            self._read_at[source_id] = time.monotonic()
            return changed

    def read_at(self, source_id: str) -> float | None:
        """When ``source_id`` was last actually read (monotonic), if ever."""
        return self._read_at.get(source_id)

    def _token(self, adapter: SourceAdapter) -> Hashable | None:
        try:
            stamp = adapter.stamp() if adapter.is_available() else ()
        except Exception:  # noqa: BLE001 - cannot tell: read it
            logger.debug("Stamping %s failed", adapter.source_id, exc_info=True)
            return None
        if stamp is None:
            return None
        try:
            privacy = self.privacy_version() if self.privacy_version else None
        except Exception:  # noqa: BLE001
            return None
        return stamp, privacy

    def _unchanged(self, source_id: str, adapter: SourceAdapter, token: Hashable | None) -> bool:
        """Whether reading ``source_id`` now would give exactly what the index holds."""
        now = time.monotonic()
        last = self._seen.get(source_id)
        if token is None or last is None or token != last:
            return False
        if now - self._read_at.get(source_id, 0.0) >= self.full_check_seconds:
            return False
        return not self._can_age(source_id, adapter.status_window)

    def _can_age(self, source_id: str, window: float) -> bool:
        """Whether a listed status can still change with time alone.

        "running" turns "unknown", and "unknown" turns "idle", a while after a
        chat's last write; only chats written within ``window`` can still do so.
        """
        if window <= 0:
            return False
        since = datetime.now(UTC) - timedelta(seconds=window)
        for row in self.index.rows(("", source_id)):
            if row.run_status not in ("running", "unknown"):
                continue
            stamp = row.status_updated_at or row.updated_at
            if stamp is None:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            if stamp >= since:
                return True
        return False

    def list_sessions(
        self,
        sources: list[str] | None = None,
        include_subagents: bool = False,
        include_approval_reviews: bool = False,
        include_forks: bool = False,
        include_peers: bool = True,
    ) -> list[SessionSummary]:
        """Merged, newest-first listing across sources and, by default, other machines.

        Returned summaries are shared with the index; copy before mutating.
        """
        for source_id in self.adapters:
            self.refresh_source(source_id, only_if_unknown=True)
        pool = self.index.sessions()
        if self.archive is not None:
            live = {s.id for s in pool}
            pool = pool + [
                s.model_copy(update={"from_archive": True, "run_status": "idle"})
                for s in self.archive.summaries().values()
                if s.id not in live
            ]
        merged = [
            s
            for s in self.public(pool)
            if (not sources or s.source in sources)
            and (include_subagents or not s.is_subagent)
            and (include_approval_reviews or not s.is_approval_review)
            and (include_forks or not s.is_fork)
            and (include_peers or s.device is None)
        ]
        merged.sort(key=_sort_key, reverse=True)
        return merged

    def get_session(self, global_id: str, use_archive: bool = True) -> SessionDetail | None:
        """The live transcript, or CCS's archived copy once the tool no longer has it."""
        if self.is_private(global_id):
            return None
        try:
            session = self._live_session(global_id)
        except PeerUnavailable:
            if not use_archive or self.archive is None:
                raise
            session = None
        if session is None and use_archive and self.archive is not None:
            session = self.archive.load(global_id)
            if session is not None:
                session.from_archive = True
                session.run_status = "idle"
        if session is not None and self.is_private(global_id, session):
            return None
        return session

    def _live_session(self, global_id: str) -> SessionDetail | None:
        remote = split_peer_id(global_id)
        if remote is not None:
            peer = next((p for p in self.peers if p.name == remote[0]), None)
            known = self.index.get(global_id)
            version = str(known.updated_at) if known else ""
            return peer.get_session(remote[1], version) if peer else None
        parsed = split_global_id(global_id)
        if parsed is None:
            return None
        source_id, native_id = parsed
        adapter = self.adapters.get(source_id)
        if adapter is None or not adapter.is_available():
            return None

        session = adapter.get_session(native_id)
        if session is None:
            return None

        session = session.model_copy(deep=True)

        session.id = make_global_id(source_id, session.id)
        if session.parent_session_id:
            session.parent_session_id = make_global_id(source_id, session.parent_session_id)
        if session.fork_of:
            session.fork_of = make_global_id(source_id, session.fork_of)
        for child in list(session.subagents) + list(session.approval_reviews) + list(session.forks):
            child.id = make_global_id(source_id, child.id)
            if child.parent_session_id:
                child.parent_session_id = make_global_id(source_id, child.parent_session_id)
            if child.fork_of:
                child.fork_of = make_global_id(source_id, child.fork_of)
        # Agent-run links inside the transcript must open by the same global id.
        for message in session.messages:
            for block in message.blocks:
                detail = getattr(block, "detail", None)
                if getattr(detail, "child_session_id", None):
                    detail.child_session_id = make_global_id(source_id, detail.child_session_id)
        return session


def make_global_id(source_id: str, native_id: str) -> str:
    if native_id.startswith(f"{source_id}{SEPARATOR}"):
        return native_id
    return f"{source_id}{SEPARATOR}{native_id}"


def split_global_id(global_id: str) -> tuple[str, str] | None:
    source_id, separator, native_id = global_id.partition(SEPARATOR)
    if not separator or not native_id:
        return None
    return source_id, native_id


def _sort_key(session: SessionSummary):
    from datetime import datetime

    return session.updated_at or session.created_at or datetime.min
