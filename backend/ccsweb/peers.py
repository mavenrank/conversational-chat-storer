"""Chat history from the user's other machines.

Each machine runs its own ``ccsweb`` API on its private (Tailscale) address,
protected by a shared token. This machine merges their listings, so every
transcript stays on the machine that recorded it and is read on demand.

Peers are configured in ``~/.ccsweb/peers.json``::

    {"peers": [{"name": "friday-mba", "url": "http://friday-mba:8787", "token": "...",
                "poll_seconds": 20}]}

Remote sessions get ids of the form ``@<device>/<source>:<native-id>`` and a
``device`` label. A peer that is offline keeps its last listing (marked stale)
so its chats do not vanish from the sidebar while a laptop sleeps.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

from ccsweb.models import SessionDetail, SessionSummary

logger = logging.getLogger(__name__)

PEER_PREFIX = "@"


def peer_id(device: str, global_id: str) -> str:
    if global_id.startswith(PEER_PREFIX):
        return global_id
    return f"{PEER_PREFIX}{device}/{global_id}"


def split_peer_id(value: str) -> tuple[str, str] | None:
    if not value.startswith(PEER_PREFIX):
        return None
    device, slash, rest = value[1:].partition("/")
    if not slash or not device or not rest:
        return None
    return device, rest


class PeerUnavailable(RuntimeError):
    """The machine holding a transcript could not be reached."""


@dataclass
class PeerStatus:
    name: str
    url: str
    online: bool = False
    session_count: int = 0
    last_seen: str | None = None
    error: str | None = None


@dataclass
class Peer:
    name: str
    url: str
    token: str = ""
    list_ttl_seconds: float = 20
    #: A cold listing on a slow machine can take a while; it runs off the hot path.
    timeout_seconds: float = 60
    first_wait_seconds: float = 3
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _listing: tuple[float, list[SessionSummary]] | None = field(default=None, init=False)
    _details: OrderedDict[str, tuple[str, SessionDetail]] = field(
        default_factory=OrderedDict, init=False
    )
    _status: PeerStatus | None = field(default=None, init=False)
    _refresher: threading.Thread | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.url = self.url.rstrip("/")
        self._status = PeerStatus(self.name, self.url)

    # HTTP -------------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = f"?{urllib.parse.urlencode(params, doseq=True)}" if params else ""
        request = urllib.request.Request(f"{self.url}{path}{query}")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))

    # Listing ----------------------------------------------------------------

    def list_sessions(self) -> list[SessionSummary]:
        """The latest listing, never waiting on the network for long.

        A sleeping laptop must not stall the sidebar, so stale listings are
        refreshed on a background thread. Only the very first request waits,
        briefly, so a quick peer shows up on the first page load.
        """
        with self._lock:
            fresh = self._listing and monotonic() - self._listing[0] < self.list_ttl_seconds
            if not fresh and (self._refresher is None or not self._refresher.is_alive()):
                self._refresher = threading.Thread(
                    target=self.refresh, name=f"peer-{self.name}", daemon=True
                )
                self._refresher.start()
            first = self._listing is None
            refresher = self._refresher
        if first and refresher is not None:
            refresher.join(self.first_wait_seconds)
        with self._lock:
            return self._listing[1] if self._listing else []

    def refresh(self) -> None:
        try:
            raw = self._get(
                "/api/sessions",
                {
                    "include_subagents": "true",
                    "include_approval_reviews": "true",
                    "include_forks": "true",
                    "with_costs": "true",
                    "local_only": "true",
                    "limit": 5000,
                },
            )
            sessions = [self._localize(SessionSummary.model_validate(s)) for s in raw]
        except (OSError, ValueError, urllib.error.URLError) as exc:
            with self._lock:
                self._status.online = False
                self._status.error = _describe(exc)
                # Keep the last listing visible; retry after the TTL.
                self._listing = monotonic(), self._listing[1] if self._listing else []
            return
        with self._lock:
            self._listing = monotonic(), sessions
            self._status.online = True
            self._status.error = None
            self._status.session_count = sum(
                not (s.is_subagent or s.is_approval_review or s.is_fork) for s in sessions
            )
            self._status.last_seen = datetime.now(UTC).isoformat()

    def status(self) -> PeerStatus:
        self.list_sessions()
        with self._lock:
            return PeerStatus(**vars(self._status))

    # Detail -----------------------------------------------------------------

    def get_session(self, remote_id: str) -> SessionDetail | None:
        """Full transcript by the peer's own global id (``source:native``)."""
        known = {s.id: s for s in self.list_sessions()}
        summary = known.get(peer_id(self.name, remote_id))
        version = str(summary.updated_at) if summary else ""
        with self._lock:
            cached = self._details.get(remote_id)
            if cached and summary and cached[0] == version:
                self._details.move_to_end(remote_id)
                return cached[1].model_copy(deep=True)
        try:
            raw = self._get(
                f"/api/sessions/{urllib.parse.quote(remote_id, safe='')}", {"full": "true"}
            )
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise PeerUnavailable(f"{self.name}: {_describe(exc)}") from exc
        except (OSError, ValueError) as exc:
            raise PeerUnavailable(f"{self.name} is offline or not running CCS") from exc
        detail = self._localize(SessionDetail.model_validate(raw))
        for message in detail.messages:
            for block in message.blocks:
                child = getattr(getattr(block, "detail", None), "child_session_id", None)
                if child:
                    block.detail.child_session_id = peer_id(self.name, child)
        for group in (detail.subagents, detail.approval_reviews, detail.forks):
            for index, child in enumerate(group):
                group[index] = self._localize(child)
        with self._lock:
            self._details[remote_id] = version, detail
            while len(self._details) > 4:
                self._details.popitem(last=False)
        return detail.model_copy(deep=True)

    def _localize(self, session):
        session.id = peer_id(self.name, session.id)
        if session.parent_session_id:
            session.parent_session_id = peer_id(self.name, session.parent_session_id)
        if session.fork_of:
            session.fork_of = peer_id(self.name, session.fork_of)
        session.device = self.name
        return session


def _describe(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return "Wrong token" if exc.code in (401, 403) else f"HTTP {exc.code}"
    reason = getattr(exc, "reason", None) or exc
    return f"Unreachable: {reason}"


def load_peers(path: Path) -> list[Peer]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logger.warning("Could not read %s", path)
        return []
    peers = []
    for entry in data.get("peers", []) if isinstance(data, dict) else []:
        try:
            peer = Peer(str(entry["name"]), str(entry["url"]), str(entry.get("token", "")))
            # A fragile machine can be polled rarely ("poll_seconds": 300).
            peer.list_ttl_seconds = float(entry.get("poll_seconds", peer.list_ttl_seconds))
            peers.append(peer)
        except (KeyError, TypeError, ValueError):
            continue
    return peers
