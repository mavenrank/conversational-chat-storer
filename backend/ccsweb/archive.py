"""Local archive of normalised sessions.

Chat stores are volatile in ways that are easy to miss: opencode has an open
issue about unbounded session growth and prunes, Codex rollouts can be cleaned
up, Gemini's `tmp/` directory is by definition temporary, and reinstalling a
tool or moving machines loses everything. This module snapshots sessions into a
directory we own, in *our* normalised schema, so history survives the source.

Layout::

    <archive_root>/
        index.json                     manifest: id -> {hash, archived_at, ...}
        sessions/<source>/<id>.json    one normalised SessionDetail per file

Design points:

* Snapshots are stored post-normalisation, so restoring does not depend on the
  original tool's format still being parseable.
* Content-hashed. Re-archiving an unchanged session is a no-op, which makes the
  operation cheap to run on a schedule.
* Never deletes from a source. This is strictly additive.
* Incremental. Each entry keeps the listing signature it was saved at, so a
  run only reads transcripts that changed since, and the manifest is written
  once per run rather than once per chat.
* A safety net for the listing. Claude Code deletes transcripts after 30 days
  by default; once a chat disappears from its tool, the registry serves the
  archived copy instead, so it never drops out of history.
* The full payload is written, not the elided form the API returns, otherwise
  the archive would lose exactly the file contents worth keeping.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ccsweb import quiet
from ccsweb.models import SessionDetail, SessionSummary

INDEX_NAME = "index.json"
SESSIONS_DIR = "sessions"

logger = logging.getLogger(__name__)


@dataclass
class ArchiveEntry:
    """One row of the manifest."""

    id: str
    source: str
    title: str
    #: Hash of the serialised session, used to skip unchanged re-archives.
    content_hash: str
    archived_at: str
    message_count: int
    path: str
    #: Listing signature when saved; unchanged means no need to reread it.
    signature: str = ""
    #: The listing row, so history can show the chat without opening its file.
    summary: dict | None = None


@dataclass
class ArchiveResult:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    failed: int = 0
    skipped: int = 0
    #: Still changing and saved recently: backed up once it settles.
    deferred: int = 0
    errors: list[str] = field(default_factory=list)


def signature(summary: SessionSummary) -> str:
    """Changes whenever a chat gains turns, tokens, a title or a status."""
    return "|".join(
        (
            str(summary.updated_at),
            str(summary.message_count),
            str(summary.usage.total_tokens),
            summary.title,
            summary.run_status,
        )
    )


class Archive:
    """Read/write access to the local session archive."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.index_path = root / INDEX_NAME
        self._lock = threading.RLock()
        self._entries: dict[str, ArchiveEntry] | None = None
        self._summaries: dict[str, SessionSummary] | None = None
        #: One run at a time; the background worker and the button share it.
        self._run_lock = threading.Lock()
        self.last_run: dict | None = None

    # ------------------------------------------------------------------ #
    # Manifest
    # ------------------------------------------------------------------ #

    def load_index(self) -> dict[str, ArchiveEntry]:
        with self._lock:
            if self._entries is None:
                self._entries = self._read_index()
            return self._entries

    def _read_index(self) -> dict[str, ArchiveEntry]:
        if not self.index_path.exists():
            return {}
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A corrupt manifest must not block archiving; it gets rebuilt.
            return {}
        entries: dict[str, ArchiveEntry] = {}
        for key, value in (raw.get("entries") or {}).items():
            try:
                entries[key] = ArchiveEntry(**value)
            except TypeError:
                continue
        return entries

    def save_index(self, entries: dict[str, ArchiveEntry] | None = None) -> None:
        with self._lock:
            if entries is not None:
                self._entries = entries
            entries = self.load_index()
            self._summaries = None
            self.root.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 2,
                "updated_at": _now(),
                "entries": {k: asdict(v) for k, v in entries.items()},
            }
            # Write via a temp file so an interrupted run cannot truncate the index.
            temp = self.index_path.with_suffix(".json.tmp")
            temp.write_text(json.dumps(payload), encoding="utf-8")
            temp.replace(self.index_path)

    # ------------------------------------------------------------------ #
    # Writing
    # ------------------------------------------------------------------ #

    def store(
        self, session: SessionDetail, summary: SessionSummary | None = None, save: bool = True
    ) -> str:
        """Write one session and return its status: added/updated/unchanged."""
        body = session.model_dump_json()
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        row = summary or session
        listing = SessionSummary.model_validate(
            row.model_dump(exclude={"messages", "subagents", "approval_reviews", "forks"})
        ).model_dump(mode="json", exclude={"cost_estimate"})

        with self._lock:
            entries = self.load_index()
            existing = entries.get(session.id)
            status = "unchanged"
            if not existing or existing.content_hash != digest:
                relative = Path(SESSIONS_DIR) / session.source / f"{_safe(session.id)}.json"
                target = self.root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_suffix(".json.tmp")
                temp.write_text(body, encoding="utf-8")
                temp.replace(target)
                status = "updated" if existing else "added"
                path = str(relative).replace("\\", "/")
            else:
                path = existing.path
            entries[session.id] = ArchiveEntry(
                id=session.id,
                source=session.source,
                title=session.title,
                content_hash=digest,
                archived_at=_now() if status != "unchanged" else existing.archived_at,
                message_count=len(session.messages),
                path=path,
                signature=signature(row),
                summary=listing,
            )
            self._summaries = None
            if save:
                self.save_index()
        return status

    def archive_all(
        self,
        registry,
        sources: list[str] | None = None,
        pause: Callable[[SessionSummary], float] | None = None,
        skip_device: Callable[[str], bool] | None = None,
        stop: threading.Event | None = None,
        settling: Callable[[SessionSummary, ArchiveEntry], bool] | None = None,
    ) -> ArchiveResult:
        """Snapshot every chat whose listing changed since it was last saved.

        ``pause`` returns seconds to wait after reading a chat (to go easy on
        other machines); ``skip_device`` leaves out machines that are offline;
        ``settling`` holds back a chat that already has a copy and is still
        changing, so a long chat an agent is writing is not reread every round.
        """
        result = ArchiveResult()
        if not self._run_lock.acquire(blocking=False):
            result.errors.append("A backup is already running.")
            return result
        started = _now()
        try:
            summaries = registry.list_sessions(
                sources=sources,
                include_subagents=True,
                include_approval_reviews=True,
                include_forks=True,
            )
            entries = self.load_index()
            pending = 0
            for summary in summaries:
                if stop is not None and stop.is_set():
                    break
                if summary.from_archive:
                    continue
                known = entries.get(summary.id)
                if known and known.signature == signature(summary):
                    result.unchanged += 1
                    continue
                if summary.device and skip_device and skip_device(summary.device):
                    result.skipped += 1
                    continue
                if known and settling and settling(summary, known):
                    result.deferred += 1
                    continue
                try:
                    detail = registry.get_session(summary.id, use_archive=False)
                    if detail is None:
                        result.failed += 1
                        result.errors.append(f"{summary.id}: could not be loaded")
                        continue
                    status = self.store(detail, summary, save=False)
                    setattr(result, status, getattr(result, status) + 1)
                    pending += 1
                    if pending >= 50:
                        self.save_index()
                        pending = 0
                except Exception as exc:  # noqa: BLE001 - one bad session must not stop the run
                    result.failed += 1
                    result.errors.append(f"{summary.id}: {exc}")
                if summary.device and pause:
                    time.sleep(pause(summary))
            if pending:
                self.save_index()
        finally:
            self.last_run = {
                "started_at": started,
                "finished_at": _now(),
                **{k: v for k, v in asdict(result).items() if k != "errors"},
            }
            self._run_lock.release()
        return result

    # ------------------------------------------------------------------ #
    # Reading
    # ------------------------------------------------------------------ #

    def summaries(self) -> dict[str, SessionSummary]:
        """Listing rows of everything archived, by id. Cached until the next write."""
        with self._lock:
            if self._summaries is None:
                rows = {}
                for entry in self.load_index().values():
                    if not entry.summary:
                        continue
                    try:
                        rows[entry.id] = SessionSummary.model_validate(entry.summary)
                    except ValueError:
                        continue
                self._summaries = rows
            return self._summaries

    def list_sessions(self) -> list[SessionSummary]:
        """Summaries of everything archived, newest first."""
        summaries = list(self.summaries().values())
        summaries.sort(key=lambda s: s.updated_at or s.created_at or datetime.min, reverse=True)
        return summaries

    def load(self, session_id: str) -> SessionDetail | None:
        entry = self.load_index().get(session_id)
        if entry is None:
            return None
        path = self.root / entry.path
        try:
            return SessionDetail.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def stats(self) -> dict:
        entries = self.load_index()
        by_source: dict[str, int] = {}
        for entry in entries.values():
            by_source[entry.source] = by_source.get(entry.source, 0) + 1
        return {
            "session_count": len(entries),
            "by_source": by_source,
            "root": str(self.root),
            "size_bytes": _dir_size(self.root),
            "last_run": self.last_run,
        }


class _Budget:
    """Stops a backup pass when asked to, or when a catch-up has had its minute."""

    def __init__(self, stop: threading.Event) -> None:
        self._stop = stop

    def is_set(self) -> bool:
        return self._stop.is_set() or quiet.yielding("backups")


class ArchiveWorker:
    """Backs up changed chats in the background, so nothing depends on a button.

    Runs once the first index pass is done, then every ``interval`` seconds.
    Other machines are read one chat at a time with a pause between reads
    (longer for machines polled less often, such as a fragile old laptop), and
    offline machines are skipped until they return.
    """

    interval = 600.0
    #: A chat with a copy is saved again once it has been quiet this long...
    settle_seconds = 600.0
    #: ...or when its copy is this old, even if it never goes quiet.
    refresh_seconds = 6 * 3600.0

    def __init__(self, archive: Archive, registry, ready: threading.Event) -> None:
        self.archive = archive
        self.registry = registry
        self.ready = ready
        self._stop = threading.Event()
        self.on_done: Callable[[ArchiveResult], None] | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="ccs-archive", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _pause(self, summary: SessionSummary) -> float:
        peer = next((p for p in self.registry.peers if p.name == summary.device), None)
        return max(1.0, (peer.list_ttl_seconds if peer else 60) / 60)

    def _offline(self, device: str) -> bool:
        peer = next((p for p in self.registry.peers if p.name == device), None)
        return peer is None or not peer.status().online

    def _settling(self, summary: SessionSummary, known: ArchiveEntry) -> bool:
        now = datetime.now(UTC)
        changed = summary.updated_at
        if changed.tzinfo is None:
            changed = changed.replace(tzinfo=UTC)
        if (now - changed).total_seconds() >= self.settle_seconds:
            return False
        try:
            saved = datetime.fromisoformat(known.archived_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        if saved.tzinfo is None:
            saved = saved.replace(tzinfo=UTC)
        return (now - saved).total_seconds() < self.refresh_seconds

    def run(self) -> ArchiveResult:
        started = time.monotonic()
        with quiet.heavy:
            result = self.archive.archive_all(
                self.registry,
                pause=self._pause,
                skip_device=self._offline,
                stop=_Budget(self._stop),
                settling=self._settling,
            )
        if result.added or result.updated:
            logger.info(
                "Backed up %d new and %d changed chats in %.0f s",
                result.added,
                result.updated,
                time.monotonic() - started,
            )
        if self.on_done:
            self.on_done(result)
        return result

    def _loop(self) -> None:
        self.ready.wait()
        while not self._stop.is_set():
            if not quiet.wait_until_idle(self._stop, "backups"):
                return
            try:
                self.run()
            except Exception:  # noqa: BLE001 - keep backing up on the next round
                logger.exception("Background backup failed")
            self._stop.wait(self.interval)


def _safe(value: str) -> str:
    """Make a global id safe as a filename (ids contain ':' and may contain '/')."""
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in value)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
