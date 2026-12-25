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
from collections.abc import Callable
from dataclasses import dataclass, field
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

    def snapshot(self) -> T3Snapshot:
        """The current state, re-read when the database changed (at most every 5 s)."""
        with self._lock:
            if self._disabled or monotonic() - self._checked < self.min_interval:
                return self._snapshot
            self._checked = monotonic()
            stamp = self._file_stamp()
            if stamp is None or stamp == self._stamp:
                return self._snapshot
            try:
                self._snapshot = self._read()
                self._stamp = stamp
                if self.on_change:
                    self.on_change()
            except _Unsupported as exc:
                log.warning("T3 Code state not read: %s", exc)
                self._disabled = True
            except sqlite3.Error as exc:
                log.info("T3 Code state unavailable for now: %s", exc)
            return self._snapshot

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
