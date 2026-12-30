"""Which chats T3 Code started from which: read from T3 Code's own state.

T3 Code keeps a projection of every thread it runs in
``~/.t3/userdata/statev2.sqlite``. Four small tables say how its threads relate
and which native chat (a Claude or Codex transcript CCS already lists) each one
is; project titles (``projection_projects``) mark fleet threads private.
This module reads only those columns, read-only, with a short-lived
connection, and never opens message, search, auth or peer tables.

If the schema is not one this was written against, it logs once and reports
nothing; CCS works the same without it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic

log = logging.getLogger(__name__)

DEFAULT_PATH = Path.home() / ".t3" / "userdata" / "statev2.sqlite"
#: The oldest schema this was checked against (effect_sql_migrations max id).
MIN_MIGRATION = 150
_REQUIRED = {
    "orchestration_v2_projection_provider_threads": {"thread_id", "provider", "payload_json"},
    "orchestration_v2_projection_threads": {
        "thread_id",
        "project_id",
        "title",
        "created_at",
        "payload_json",
    },
    "orchestration_v2_projection_subagents": {
        "thread_id",
        "child_thread_id",
        "origin",
        "status",
        "provider",
        "payload_json",
    },
}
#: T3 Code's provider names, as CCS source ids.
_SOURCES = {"claudeAgent": "claude", "codex": "codex", "opencode": "opencode", "gemini": "gemini"}


@dataclass
class T3Thread:
    id: str
    title: str = ""
    created_at: str | None = None
    parent: str | None = None
    #: ``subagent`` or ``fork``, as T3 Code records it.
    relationship: str | None = None
    root: str | None = None
    #: CCS chat ids of the native transcripts behind this thread.
    chats: list[str] = field(default_factory=list)
    settled: bool = False
    running: bool = False
    #: Open approvals and questions waiting for the person.
    pending_requests: int = 0
    #: Background tasks the agent started and has not collected.
    background: list[str] = field(default_factory=list)
    #: Status of the thread's latest run: ``completed``, ``cancelled``,
    #: ``failed``, ``interrupted``, ``running``…
    last_run: str = ""
    #: The T3 project's title, e.g. ``fleet``; decides privacy (see ccsweb.private).
    project: str = ""


@dataclass
class T3Child:
    """A run T3 Code started for a thread: a delegated task or a native subagent."""

    parent: str
    child: str
    #: ``app_owned`` (delegate_task) or ``provider_native`` (the agent's own subagent).
    origin: str
    status: str
    provider: str
    model: str = ""
    title: str = ""
    started_at: str | None = None
    completed_at: str | None = None


@dataclass
class T3Snapshot:
    threads: dict[str, T3Thread] = field(default_factory=dict)
    children: dict[str, T3Child] = field(default_factory=dict)
    #: CCS chat id → T3 thread id.
    by_chat: dict[str, str] = field(default_factory=dict)

    def privacy_key(self) -> int:
        """Changes when anything privacy reads changes: chat mapping and lineage."""
        return hash(
            (
                frozenset(self.by_chat.items()),
                frozenset((t.id, t.parent, t.root, t.project) for t in self.threads.values()),
            )
        )


class T3State:
    def __init__(self, path: Path = DEFAULT_PATH, min_interval: float = 5.0) -> None:
        #: Called after a re-read, so listings that show activity refresh.
        self.on_change: Callable[[], None] | None = None
        self.path = path
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._snapshot = T3Snapshot()
        self._stamp: tuple | None = None
        self._checked = -1e9
        self._disabled = False
        #: Background readers (see :meth:`snapshot_for`): when the last read was,
        #: chats already looked up and not found, and until when to keep looking.
        self._read_at = -1e9
        self._unmatched: set[str] = set()
        self._recheck_until = -1e9
        self._privacy_key = 0
        #: The privacy watch (see :meth:`check_privacy`): its own read-only connection,
        #: what it last looked at, and the private projects it last found.
        self._probe_db: sqlite3.Connection | None = None
        self._probe_key: tuple | None = None
        self._probe_retry = -1e9
        self._projects_mark: object = None
        self._private_projects: dict[str, str] | None = None
        self._probe_wanted: frozenset[str] | None = None

    def _file_stamp(self) -> tuple | None:
        stamps = []
        for suffix in ("", "-wal"):
            try:
                info = Path(f"{self.path}{suffix}").stat()
            except OSError:
                if not suffix:
                    return None
                continue
            stamps.append((info.st_mtime_ns, info.st_size))
        return tuple(stamps)

    #: Background readers re-read at least this often...
    background_seconds = 600.0
    #: ...and for this long after a chat T3 Code does not know yet first shows up,
    #: since T3 Code may record which thread it belongs to a moment after it starts.
    new_chat_seconds = 120.0

    def snapshot_for(self, chat_ids: Iterable[str]) -> T3Snapshot:
        """The state for deciding about ``chat_ids``, re-read only when that could matter.

        T3 Code writes its database all the time while any thread runs, and one
        read costs about 8 MB, so the indexer does not re-read on every write the
        way a page view does. It re-reads when a chat it has not seen before
        appears (and keeps re-checking for :attr:`new_chat_seconds`), and at
        least every :attr:`background_seconds` so lineage changes still land.
        """
        now = monotonic()
        with self._lock:
            known = self._snapshot.by_chat
            fresh = [c for c in chat_ids if c not in known and c not in self._unmatched]
            if fresh:
                self._unmatched.update(fresh)
                self._recheck_until = now + self.new_chat_seconds
            due = now < self._recheck_until or now - self._read_at >= self.background_seconds
        return self.snapshot() if due else self._snapshot

    def privacy_version(self) -> int:
        """Changes when a re-read changed what privacy depends on."""
        return self._privacy_key

    def snapshot(self) -> T3Snapshot:
        """The current state, re-read when the database changed (at most every 5 s)."""
        with self._lock:
            if self._disabled or monotonic() - self._checked < self.min_interval:
                return self._snapshot
            self._checked = monotonic()
            self._read_at = self._checked
            stamp = self._file_stamp()
            if stamp is None or stamp == self._stamp:
                return self._snapshot
            try:
                self._snapshot = self._read()
                self._stamp = stamp
                self._privacy_key = self._snapshot.privacy_key()
                self._unmatched.difference_update(self._snapshot.by_chat)
                if self.on_change:
                    self.on_change()
            except _Unsupported as exc:
                log.warning("T3 Code state not read: %s", exc)
                self._disabled = True
            except sqlite3.Error as exc:
                log.info("T3 Code state unavailable for now: %s", exc)
            return self._snapshot

    #: How often the privacy watch looks; a chat that turns private drops out this fast.
    privacy_seconds = 5.0

    def check_privacy(self, projects: Iterable[str]) -> bool:
        """Notice within seconds that a listed chat's thread moved into a private project.

        The indexer's copy of T3 Code's state is re-read fully only for new chats or
        every :attr:`background_seconds` (one read is about 8 MB). This looks only
        when the database changed, and reads only two small index ranges, about
        10-20 KB: whether any project changed (to re-learn which are private) and
        which threads are in the private ones now. A known thread found newly in one
        gets that project in the held snapshot, so everything privacy decides
        (listings, the sync feed, single chats, search) leaves its chats out at
        once, and :attr:`on_change` is called. Returns whether that happened.

        ``projects`` are the private project titles (``Rules.t3_projects``).
        """
        wanted = frozenset(p.lower() for p in projects)
        with self._lock:
            if self._disabled or monotonic() < self._probe_retry:
                return False
            stamp = self._file_stamp()
            key = (stamp, wanted)
            if stamp is None or key == self._probe_key:
                return False
            if stamp == self._stamp:
                self._probe_key = key  # the full read just saw this very state
                return False
            try:
                moved = self._probe(wanted)
            except sqlite3.Error as exc:
                log.debug("T3 Code privacy check failed: %s", exc)
                self._close_probe()
                self._probe_retry = monotonic() + 60.0
                return False
            self._probe_key = key
            if not moved:
                return False
            threads = dict(self._snapshot.threads)
            for thread_id, title in moved.items():
                threads[thread_id] = replace(threads[thread_id], project=title)
            self._snapshot = replace(self._snapshot, threads=threads)
            self._privacy_key = self._snapshot.privacy_key()
        log.info("%d T3 Code thread(s) moved into a private project", len(moved))
        if self.on_change:
            self.on_change()
        return True

    def _probe(self, wanted: frozenset[str]) -> dict[str, str]:
        """Known threads now in a private project their snapshot does not show."""
        if self._probe_db is None:
            self._probe_db = sqlite3.connect(
                f"{self.path.as_uri()}?mode=ro", uri=True, timeout=2, check_same_thread=False
            )
        db = self._probe_db
        # An index seek: one or two pages.
        (mark,) = db.execute("SELECT MAX(updated_at) FROM projection_projects").fetchone()
        if (
            self._private_projects is None
            or mark != self._projects_mark
            or (wanted != self._probe_wanted)
        ):
            self._private_projects = {
                project_id: title
                for project_id, title in db.execute(
                    "SELECT project_id, title FROM projection_projects"
                )
                if (title or "").lower() in wanted
            }
            self._projects_mark, self._probe_wanted = mark, wanted
        if not self._private_projects:
            return {}
        ids = sorted(self._private_projects)
        # Only the private projects' range of an index that starts with project_id.
        rows = db.execute(
            "SELECT thread_id, project_id FROM orchestration_v2_projection_threads"
            f" WHERE project_id IN ({','.join('?' * len(ids))})",
            ids,
        )
        moved = {}
        for thread_id, project_id in rows:
            title = self._private_projects[project_id]
            thread = self._snapshot.threads.get(thread_id)
            if thread is not None and thread.project != title:
                moved[thread_id] = title
        return moved

    def _close_probe(self) -> None:
        if self._probe_db is not None:
            try:
                self._probe_db.close()
            except sqlite3.Error:
                pass
            self._probe_db = None

    def close(self) -> None:
        with self._lock:
            self._close_probe()

    def _read(self) -> T3Snapshot:
        uri = f"{self.path.as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            self._check_schema(connection)
            return _load(connection)
        finally:
            connection.close()

    @staticmethod
    def _check_schema(connection: sqlite3.Connection) -> None:
        try:
            (latest,) = connection.execute(
                "SELECT MAX(migration_id) FROM effect_sql_migrations"
            ).fetchone()
        except sqlite3.Error as exc:
            raise _Unsupported("no migration table") from exc
        if latest is None or latest < MIN_MIGRATION:
            raise _Unsupported(f"schema {latest} is older than {MIN_MIGRATION}")
        for table, needed in _REQUIRED.items():
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            if not needed <= columns:
                raise _Unsupported(f"{table} lacks {sorted(needed - columns)}")


class _Unsupported(Exception):
    pass


def _json(text: str | None) -> dict:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _load(connection: sqlite3.Connection) -> T3Snapshot:
    snapshot = T3Snapshot()
    projects: dict[str, str] = {}
    try:
        projects = dict(connection.execute("SELECT project_id, title FROM projection_projects"))
    except sqlite3.Error:
        pass  # older T3 Code; privacy then rests on folders and pinned threads
    for thread_id, project_id, title, created_at, payload in connection.execute(
        "SELECT thread_id, project_id, title, created_at, payload_json"
        " FROM orchestration_v2_projection_threads"
    ):
        data = _json(payload)
        lineage = data.get("lineage") or {}
        snapshot.threads[thread_id] = T3Thread(
            settled=data.get("settledAt") is not None,
            id=thread_id,
            title=title or "",
            created_at=created_at,
            parent=lineage.get("parentThreadId"),
            relationship=lineage.get("relationshipToParent"),
            root=lineage.get("rootThreadId"),
            project=projects.get(project_id or "", "") or "",
        )
    for thread_id, provider, payload in connection.execute(
        "SELECT thread_id, provider, payload_json FROM orchestration_v2_projection_provider_threads"
    ):
        native = (_json(payload).get("nativeThreadRef") or {}).get("nativeId")
        source = _SOURCES.get(provider)
        thread = snapshot.threads.get(thread_id)
        if not native or not source or thread is None:
            continue
        chat = f"{source}:{native}"
        if chat not in thread.chats:
            thread.chats.append(chat)
        snapshot.by_chat[chat] = thread_id
    for thread_id, payload in connection.execute(
        "SELECT thread_id, payload_json FROM orchestration_v2_projection_provider_threads"
    ):
        thread = snapshot.threads.get(thread_id)
        tasks = _json(payload).get("pendingBackgroundTasks") or []
        if thread is not None and isinstance(tasks, list):
            for task in tasks:
                if isinstance(task, dict):
                    thread.background.append(str(task.get("description") or "background task"))
    try:
        for thread_id, status in connection.execute(
            "SELECT thread_id, status FROM orchestration_v2_projection_runs ORDER BY ordinal"
        ):
            if thread := snapshot.threads.get(thread_id):
                thread.last_run = status or ""
    except sqlite3.Error:
        pass
    _optional(
        connection,
        "SELECT thread_id FROM orchestration_v2_projection_runs WHERE status = 'running'",
        lambda thread: setattr(thread, "running", True),
        snapshot,
    )
    _optional(
        connection,
        "SELECT thread_id FROM orchestration_v2_projection_runtime_requests"
        " WHERE status NOT IN ('resolved', 'cancelled', 'expired')",
        lambda thread: setattr(thread, "pending_requests", thread.pending_requests + 1),
        snapshot,
    )
    for parent, child, origin, status, provider, payload in connection.execute(
        "SELECT thread_id, child_thread_id, origin, status, provider, payload_json"
        " FROM orchestration_v2_projection_subagents WHERE child_thread_id IS NOT NULL"
    ):
        data = _json(payload)
        snapshot.children[child] = T3Child(
            parent=parent,
            child=child,
            origin=origin or "",
            status=status or "",
            provider=_SOURCES.get(provider, provider or ""),
            model=str(data.get("model") or ""),
            title=str(data.get("title") or ""),
            started_at=data.get("startedAt"),
            completed_at=data.get("completedAt"),
        )
    return snapshot


def _optional(connection, sql: str, apply, snapshot: T3Snapshot) -> None:
    """Tables used only for activity; older schemas without them are fine."""
    try:
        rows = connection.execute(sql).fetchall()
    except sqlite3.Error:
        return
    for (thread_id,) in rows:
        thread = snapshot.threads.get(thread_id)
        if thread is not None:
            apply(thread)
