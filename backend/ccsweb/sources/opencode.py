"""OpenCode adapter.

Storage is a single SQLite database at ``~/.local/share/opencode/opencode.db``
with tables ``project``, ``session``, ``message`` and ``part``.

The database belongs to a live agent, so it is opened read-only (``mode=ro``).
In WAL mode a reader never blocks the writer, and unlike ``immutable=1`` it sees
writes still sitting in the WAL, so a chat in progress shows up as it happens.
If a read-only open fails (no shared-memory file yet), ``immutable=1`` is used.

**Subagents.** ``session.parent_id`` marks a session as a delegated run. On the
reference store 161 of 251 sessions were children. Listing them as ordinary
chats is what made subagents "show up as normal chats". They are returned here
flagged, and the registry hides them from the default list while attaching them
to the ``task`` call that spawned them.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ccsweb.models import (
    Message,
    ProjectRef,
    SessionDetail,
    SessionSummary,
    Usage,
)
from ccsweb.sources.base import AdapterError, SourceAdapter
from ccsweb.sources.opencode_parts import parse_part, parse_step_finish
from ccsweb.util.time import parse_epoch_ms


class OpenCodeAdapter(SourceAdapter):
    source_id = "opencode"
    display_name = "OpenCode"

    def __init__(self, root: Path | None = None) -> None:
        super().__init__(root)
        #: (file stamps, per-session usage, last part rowid read, when last read in full)
        self._usage_cache: tuple[tuple[int, int], dict[str, Usage], int, float] | None = None
        #: Per-session figures from the ``message`` table; see ``_message_index``.
        self._messages: _MessageIndex | None = None

    @staticmethod
    def default_root() -> Path:
        return Path.home() / ".local" / "share" / "opencode"

    @property
    def _db_path(self) -> Path:
        return self.root / "opencode.db"

    def is_available(self) -> bool:
        return self._db_path.exists()

    def is_relevant(self, path: Path) -> bool:
        return path.name in ("opencode.db", "opencode.db-wal")

    def _stamp(self) -> tuple[int, int]:
        """Changes land in the WAL first, so both files date the contents."""
        stamps = []
        for path in (self._db_path, self._db_path.with_name("opencode.db-wal")):
            try:
                stat = path.stat()
                # An empty WAL holds nothing, however often it is reset.
                stamps.append(stat.st_mtime_ns ^ stat.st_size if stat.st_size else 0)
            except OSError:
                stamps.append(0)
        return stamps[0], stamps[1]

    #: OpenCode writes its WAL every few seconds while it runs, and each new
    #: connection reads the WAL's frames (about 2 MB on Fjora) before any query.
    min_gap = 30.0

    def stamp(self) -> tuple[int, int]:
        return self._stamp()

    def _connect(self) -> sqlite3.Connection:
        uri = self._db_path.as_posix()
        try:
            conn = sqlite3.connect(f"file:{uri}?mode=ro", uri=True, timeout=2)
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")
            return conn
        except sqlite3.Error:
            pass
        try:
            return sqlite3.connect(f"file:{uri}?immutable=1", uri=True)
        except sqlite3.Error as exc:  # pragma: no cover - defensive
            raise AdapterError(self.source_id, f"cannot open database: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Listing
    # ------------------------------------------------------------------ #

    def list_sessions(self) -> list[SessionSummary]:
        conn = self._connect()
        try:
            columns = _columns(conn, "session")
            projects = _load_projects(conn)
            child_counts = _child_counts(conn)
            usage_by_session = self._usage_index(conn)
            messages = self._message_index(conn)
            user_counts = messages.users
            models_by_session, providers_by_session = messages.models, messages.providers

            select = ["id", "parent_id", "project_id", "directory", "title", "time_created"]
            optional = [c for c in ("time_updated", "time_archived") if c in columns]
            select += optional

            rows = conn.execute(
                f"SELECT {', '.join(select)} FROM session ORDER BY time_created DESC"
            ).fetchall()

            sessions: list[SessionSummary] = []
            for row in rows:
                record = dict(zip(select, row, strict=True))
                if record.get("time_archived"):
                    continue
                session_id = record["id"]
                parent_id = record.get("parent_id")
                sessions.append(
                    SessionSummary(
                        id=session_id,
                        source=self.source_id,
                        title=record.get("title") or "Untitled session",
                        project=projects.get(record.get("project_id") or ""),
                        cwd=record.get("directory") or "",
                        created_at=parse_epoch_ms(record.get("time_created")),
                        updated_at=parse_epoch_ms(record.get("time_updated"))
                        or parse_epoch_ms(record.get("time_created")),
                        user_message_count=user_counts.get(session_id, 0),
                        usage=usage_by_session.get(session_id, Usage()),
                        models=sorted(models_by_session.get(session_id, set())),
                        providers=sorted(providers_by_session.get(session_id, set())),
                        is_subagent=parent_id is not None,
                        parent_session_id=parent_id,
                        subagent_count=child_counts.get(session_id, 0),
                        source_path=str(self._db_path),
                    )
                )
            return sessions
        finally:
            conn.close()

    #: Parts are only ever added, so the usage index reads new rows; it is read
    #: in full this often anyway, in case a row was rewritten in place.
    full_usage_seconds = 6 * 3600.0

    def _usage_index(self, conn: sqlite3.Connection) -> dict[str, Usage]:
        """Token totals per session, aggregated from ``step-finish`` parts.

        Usage lives only on those parts, so a per-session figure needs a scan of
        them, and the store grows without limit (4.4 GB on Fjora by 12-2026, where
        a full scan read about 2 GB). The result is cached against the database
        and WAL stamps. When they change (OpenCode writes all the time while it
        runs), only parts added since the last read are scanned. The table is read
        again from the top every :attr:`full_usage_seconds`, or if rows vanished.
        """
        stamp = self._stamp()
        cached = self._usage_cache
        if cached is not None and cached[0] == stamp:
            return cached[1]
        try:
            top = conn.execute("SELECT max(rowid) FROM part").fetchone()[0] or 0
        except sqlite3.Error:
            return {}
        if (
            cached is not None
            and cached[2] <= top
            and time.monotonic() - cached[3] < self.full_usage_seconds
        ):
            totals, since, full_at = dict(cached[1]), cached[2], cached[3]
        else:
            totals, since, full_at = {}, 0, time.monotonic()
        try:
            # Bounded above too: a part written during the scan is read next time, once.
            rows = conn.execute(
                "SELECT session_id, data FROM part"
                " WHERE rowid > ? AND rowid <= ? AND data LIKE '%step-finish%'",
                (since, top),
            )
            for session_id, raw in rows:
                part = _loads(raw)
                if part.get("type") != "step-finish":
                    continue
                usage, _ = parse_step_finish(part)
                if usage is None:
                    continue
                totals[session_id] = totals.get(session_id, Usage()) + usage
        except sqlite3.Error:
            return cached[1] if cached is not None else {}

        self._usage_cache = (stamp, totals, top, full_at)
        return totals

    def _message_index(self, conn: sqlite3.Connection) -> _MessageIndex:
        """Typed turns, models and providers per session, from the ``message`` table.

        Messages are only ever added (a deleted session takes its messages with it),
        so only rows past the last one read are scanned; reading all 13 k messages
        on every change cost about 19 MB. Read again from the top when rows vanished
        or every :attr:`full_usage_seconds`, in case a row was rewritten in place.
        """
        try:
            count, top = conn.execute("SELECT count(*), max(rowid) FROM message").fetchone()
            top = top or 0
            cached = self._messages
            if (
                cached is not None
                and cached.top <= top
                and time.monotonic() - cached.full_at < self.full_usage_seconds
            ):
                index = cached.copy()
                index.add(self._new_messages(conn, cached.top, top))
                if index.count == count:
                    self._messages = index
                    return index
                # Rows vanished below the mark (a session was deleted): start over.
            index = _MessageIndex(full_at=time.monotonic())
            index.add(self._new_messages(conn, 0, top))
        except sqlite3.Error:
            return self._messages or _MessageIndex()
        self._messages = index
        return index

    @staticmethod
    def _new_messages(conn: sqlite3.Connection, since: int, top: int) -> list:
        """Rows in ``(since, top]``; bounded above so a row written meanwhile waits."""
        return conn.execute(
            "SELECT rowid, session_id, data FROM message WHERE rowid > ? AND rowid <= ?",
            (since, top),
        ).fetchall()

    # ------------------------------------------------------------------ #
    # Detail
    # ------------------------------------------------------------------ #

    def get_session(self, session_id: str) -> SessionDetail | None:
        conn = self._connect()
        try:
            columns = _columns(conn, "session")
            select = ["id", "parent_id", "project_id", "directory", "title", "time_created"]
            select += [c for c in ("time_updated",) if c in columns]

            row = conn.execute(
                f"SELECT {', '.join(select)} FROM session WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            record = dict(zip(select, row, strict=True))

            messages = list(self._iter_messages(conn, session_id))
            total_usage = Usage()
            for message in messages:
                if message.usage is not None:
                    total_usage = total_usage + message.usage

            projects = _load_projects(conn)
            subagents = self._child_summaries(conn, session_id, projects)

            return SessionDetail(
                id=session_id,
                source=self.source_id,
                title=record.get("title") or "Untitled session",
                project=projects.get(record.get("project_id") or ""),
                cwd=record.get("directory") or "",
                created_at=parse_epoch_ms(record.get("time_created")),
                updated_at=parse_epoch_ms(record.get("time_updated"))
                or parse_epoch_ms(record.get("time_created")),
                message_count=len(messages),
                user_message_count=sum(1 for m in messages if m.role == "user"),
                models=sorted({m.model for m in messages if m.model}),
                providers=sorted({m.provider for m in messages if m.provider}),
                usage=total_usage,
                is_subagent=record.get("parent_id") is not None,
                parent_session_id=record.get("parent_id"),
                subagent_count=len(subagents),
                source_path=str(self._db_path),
                messages=messages,
                subagents=subagents,
            )
        finally:
            conn.close()

    # ------------------------------------------------------------------ #

    def _iter_messages(self, conn: sqlite3.Connection, session_id: str) -> Iterator[Message]:
        rows = conn.execute(
            "SELECT id, time_created, time_updated, data FROM message "
            "WHERE session_id = ? ORDER BY time_created ASC",
            (session_id,),
        ).fetchall()

        for message_id, created, updated, raw in rows:
            data = _loads(raw)
            role = data.get("role") or "assistant"
            if role not in {"user", "assistant", "system"}:
                role = "assistant"

            blocks = []
            usage: Usage | None = None
            for (part_raw,) in conn.execute(
                "SELECT data FROM part WHERE message_id = ? ORDER BY time_created ASC",
                (message_id,),
            ):
                part = _loads(part_raw)
                if part.get("type") == "step-finish":
                    step_usage, _ = parse_step_finish(part)
                    if step_usage is not None:
                        usage = step_usage if usage is None else usage + step_usage
                    continue
                block = parse_part(part)
                if block is not None:
                    blocks.append(block)

            if not blocks:
                # Pure orchestration turn with nothing to render.
                continue

            yield Message(
                id=message_id,
                role=role,  # type: ignore[arg-type]
                blocks=blocks,
                started_at=parse_epoch_ms(created),
                completed_at=parse_epoch_ms(updated),
                model=_model_of(data),
                provider=data.get("providerID"),
                usage=usage,
            )

    def _child_summaries(
        self,
        conn: sqlite3.Connection,
        parent_id: str,
        projects: dict[str, ProjectRef],
    ) -> list[SessionSummary]:
        rows = conn.execute(
            "SELECT id, project_id, directory, title, time_created "
            "FROM session WHERE parent_id = ? ORDER BY time_created ASC",
            (parent_id,),
        ).fetchall()
        return [
            SessionSummary(
                id=row[0],
                source=self.source_id,
                title=row[3] or "Subagent run",
                project=projects.get(row[1] or ""),
                cwd=row[2] or "",
                created_at=parse_epoch_ms(row[4]),
                is_subagent=True,
                parent_session_id=parent_id,
                source_path=str(self._db_path),
            )
            for row in rows
        ]


# ---------------------------------------------------------------------- #
# SQLite helpers
# ---------------------------------------------------------------------- #


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Introspect columns so schema drift degrades instead of raising."""
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _load_projects(conn: sqlite3.Connection) -> dict[str, ProjectRef]:
    projects: dict[str, ProjectRef] = {}
    try:
        rows = conn.execute("SELECT id, worktree, name FROM project").fetchall()
    except sqlite3.Error:
        return projects
    for project_id, worktree, name in rows:
        path = worktree or ""
        projects[project_id] = ProjectRef(
            id=project_id,
            name=name or (Path(path).name if path else project_id),
            path=path,
        )
    return projects


def _child_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT parent_id, COUNT(*) FROM session WHERE parent_id IS NOT NULL GROUP BY parent_id"
        )
    }


def _loads(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _model_of(data: dict[str, Any]) -> str | None:
    model = data.get("modelID")
    if isinstance(model, str) and model:
        return model
    nested = data.get("model")
    if isinstance(nested, dict):
        inner = nested.get("modelID")
        if isinstance(inner, str) and inner:
            return inner
    return None


class _MessageIndex:
    """Running per-session tallies over the ``message`` rows read so far.

    Typed turns (not tool traffic), plus models *and* providers: the model says what
    to price, and the provider says which seller's price applies (OpenCode Go and
    Zen charge differently for identical model ids).
    """

    def __init__(self, full_at: float = 0.0) -> None:
        self.users: dict[str, int] = {}
        self.models: dict[str, set[str]] = {}
        self.providers: dict[str, set[str]] = {}
        self.top = 0
        self.count = 0
        self.full_at = full_at

    def copy(self) -> _MessageIndex:
        other = _MessageIndex(self.full_at)
        other.users = dict(self.users)
        other.models = {k: set(v) for k, v in self.models.items()}
        other.providers = {k: set(v) for k, v in self.providers.items()}
        other.top, other.count = self.top, self.count
        return other

    def add(self, rows) -> None:
        for rowid, session_id, raw in rows:
            self.top = max(self.top, rowid)
            self.count += 1
            data = _loads(raw)
            if data.get("role") == "user":
                self.users[session_id] = self.users.get(session_id, 0) + 1
            model = _model_of(data)
            if model:
                self.models.setdefault(session_id, set()).add(model)
            provider = data.get("providerID")
            if isinstance(provider, str) and provider:
                self.providers.setdefault(session_id, set()).add(provider)
