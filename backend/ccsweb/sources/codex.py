"""Read local Codex CLI/Desktop chats, archived history, and delegated runs."""

from __future__ import annotations

import json
import shlex
import time
from collections import Counter, OrderedDict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import RLock
from typing import Any

from ccsweb.models import (
    Block,
    CommandDetail,
    FileEditDetail,
    GenericDetail,
    Message,
    ProjectRef,
    SessionDetail,
    SessionSummary,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
    Usage,
)
from ccsweb.sources.base import SourceAdapter, file_stamps
from ccsweb.sources.clients import cadence_job, describe, is_automated
from ccsweb.sources.codex_history import SEPARATOR as HISTORY_SEPARATOR
from ccsweb.sources.codex_history import (
    build_messages,
    db_stamp,
    history_db,
    read_items,
    read_overview,
)
from ccsweb.sources.codex_index import (
    is_approval_review,
    read_meta,
    read_names,
    read_state,
    read_state_updated,
    read_tail,
    state_probe,
    subagent_parent,
)
from ccsweb.sources.codex_scans import ScanCache
from ccsweb.sources.opencode_parts import _CAPTION_RE
from ccsweb.sources.trim import trim_tool_output
from ccsweb.util.jsonio import iter_jsonl
from ccsweb.util.time import parse_epoch_ms, parse_iso

_TOOL_CALL_TYPES = {"custom_tool_call", "function_call"}
_TOOL_OUTPUT_TYPES = {"custom_tool_call_output", "function_call_output"}


class CodexAdapter(SourceAdapter):
    source_id = "codex"
    display_name = "Codex"

    def __init__(self, root: Path | None = None, scan_cache: Path | None = None) -> None:
        """``scan_cache`` enables the background worker that makes counts exact."""
        super().__init__(root)
        self._lock = RLock()
        self._heads: dict[Path, tuple[tuple[int, int], dict]] = {}
        self._tails: dict[Path, tuple[tuple[int, int], SessionSummary]] = {}
        self._scans = ScanCache(scan_cache)
        self._details: OrderedDict[Path, tuple[tuple, SessionDetail]] = OrderedDict()
        self._history_overview: tuple[tuple, dict] | None = None
        #: (stamps, read_state result) and (stamp, read_names result): both files
        #: are rewritten rarely but listed every time anything else changes.
        self._state: tuple[tuple, tuple[dict, dict]] | None = None
        self._state_probe: dict | None = None
        self._state_read_at = 0.0
        self._names: tuple[tuple, dict] | None = None

    @property
    def scan_cache(self) -> ScanCache:
        return self._scans

    @staticmethod
    def default_root() -> Path:
        return Path.home() / ".codex"

    def is_available(self) -> bool:
        return (
            any((self.root / d).is_dir() for d in ("sessions", "archived_sessions"))
            or history_db(self.root) is not None
        )

    def is_relevant(self, path: Path) -> bool:
        # The root also holds busy logs and caches; only these feed the listing.
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return False
        if not parts:
            return False
        if parts[0] in ("sessions", "archived_sessions"):
            return path.name.startswith("rollout-")
        if len(parts) != 1 or path.name.endswith(("-shm", ".lock")):
            # SQLite touches -shm on every read, Codex's own included: not a change.
            return False
        return path.name.startswith(("state_", "thread_history_", "session_index"))

    #: A running thread turns "unknown" 10 min after its last update (see ``_finish``).
    status_window = 11 * 60.0

    def _databases(self) -> list[Path]:
        """Codex's state and history databases with their WALs (never the -shm files)."""
        found = []
        for pattern in ("state_*.sqlite", "thread_history_*.sqlite"):
            for db in self.root.glob(pattern):
                found += [db, db.with_name(db.name + "-wal")]
        return found

    def stamp(self) -> tuple:
        files = [*self._rollouts(), *self._databases(), self.root / "session_index.jsonl"]
        # Exact counts finish in the background and change the listing too.
        return file_stamps(files), self._scans.version

    #: The state table is read whole (about 13 MB on Fjora) at least this often
    #: while its database changes; in between, a probe of its indexes decides.
    state_full_seconds = 600.0

    def _read_state(self) -> tuple[dict, dict]:
        """``read_state``, reading only what changed when it can tell.

        Codex writes its state database for reasons that leave the threads alone,
        and while a thread runs it bumps that thread's ``updated_at_ms``. A probe
        of the indexes (about 0.1 MB) decides: nothing moved, keep the rows; only
        the newest update moved, read the rows updated since (indexed); anything
        else, or :attr:`state_full_seconds` since the last full read, read it all.
        """
        stamp = file_stamps(p for p in self._databases() if p.name.startswith("state_"))
        if self._state is not None and self._state[0] == stamp:
            return self._state[1]
        probe = state_probe(self.root)
        last = self._state_probe
        now = time.monotonic()
        if (
            self._state is not None
            and probe is not None
            and last is not None
            and now - self._state_read_at < self.state_full_seconds
            and all(probe[k] == last[k] for k in ("path", "count", "recency", "edges"))
        ):
            if probe["updated"] == last["updated"]:
                # Keep the old stamp: the next look probes again, and the periodic
                # full read still comes round.
                return self._state[1]
            changed = read_state_updated(probe["path"], last["updated"] or 0)
            if changed is not None:
                rows, parents = self._state[1]
                rows = {**rows, **changed}
                self._state = stamp, (rows, parents)
                self._state_probe = probe
                return self._state[1]
        self._state = stamp, read_state(self.root)
        self._state_probe, self._state_read_at = probe, now
        return self._state[1]

    def _read_names(self) -> dict:
        stamp = file_stamps([self.root / "session_index.jsonl"])
        if self._names is None or self._names[0] != stamp:
            self._names = stamp, read_names(self.root)
        return self._names[1]

    def _rollouts(self) -> list[Path]:
        return [
            p
            for d in ("sessions", "archived_sessions")
            for pattern in ("rollout-*.jsonl", "rollout-*.jsonl.zst")
            for p in (self.root / d).rglob(pattern)
        ]

    def _index(self) -> dict[str, SessionSummary]:
        rows, parents = self._read_state()
        names = self._read_names()
        paths = self._rollouts()
        chosen: dict[str, tuple[Path, dict, tuple[int, int]]] = {}
        for path in paths:
            try:
                stamp = _stamp(path)
            except OSError:
                continue
            cached = self._heads.get(path)
            meta = cached[1] if cached and cached[0] == stamp else read_meta(path)
            self._heads[path] = stamp, meta
            if not meta:
                continue
            # session_id can identify the parent; id identifies this thread.
            native_id = str(meta.get("id") or meta.get("session_id") or path.stem)
            previous = chosen.get(native_id)
            indexed_path = rows.get(native_id, {}).get("rollout_path")
            if previous and _same_path(previous[0], indexed_path):
                continue
            if previous and not _same_path(path, indexed_path) and stamp <= previous[2]:
                continue
            chosen[native_id] = path, meta, stamp
        live = set(paths)
        self._heads = {p: v for p, v in self._heads.items() if p in live}
        self._tails = {p: v for p, v in self._tails.items() if p in live}
        self._details = OrderedDict(
            (p, v) for p, v in self._details.items() if p in live or HISTORY_SEPARATOR in str(p)
        )
        overview = self._overview()
        summaries = {}
        live_keys = set()
        for native_id, (path, meta, stamp) in chosen.items():
            row = rows.get(native_id, {})
            key = str(path)
            live_keys.add(key)
            exact = self._scans.get(key, stamp)
            cached = self._details.get(path)
            if exact is not None:
                summary = exact
            elif cached and cached[0] == stamp:
                summary = SessionSummary.model_validate(cached[1].model_dump())
            elif not row and path.suffix != ".zst":
                # CLI-only installs have no native index to list from; read it now.
                summary = self._full_summary(path, native_id)
                summary.counts_exact = True
                self._scans.put(key, stamp, summary)
            else:
                if path.suffix == ".zst":
                    # Compressed rollouts cannot be tail-read; list from the index.
                    summary = _summary(native_id, path, meta, [])
                    info = overview.get(native_id)
                    if info:
                        summary.message_count = info.items
                        summary.user_message_count = info.user_items
                        if info.last_ms:
                            summary.updated_at = parse_epoch_ms(info.last_ms)
                else:
                    cached_tail = self._tails.get(path)
                    if cached_tail and cached_tail[0] == stamp:
                        summary = cached_tail[1].model_copy(deep=True)
                    else:
                        summary = _summary(native_id, path, meta, read_tail(path))
                        self._tails[path] = stamp, summary.model_copy(deep=True)
                summary.counts_exact = False
                self._scans.request(
                    key,
                    stamp,
                    lambda path=path, native_id=native_id: self._full_summary(path, native_id),
                    priority=stamp[0],
                )
            summaries[native_id] = self._finish(
                native_id, summary, meta, row, names, "archived_sessions" in path.parts, parents
            )
        history = self._history_summaries(rows, set(summaries), overview)
        live_keys.update(s.source_path for s in history.values())
        self._scans.prune(live_keys)
        for native_id, summary in history.items():
            row = rows.get(native_id, {})
            summaries[native_id] = self._finish(native_id, summary, {}, row, names, False, parents)
        subagents: Counter[str] = Counter()
        reviews: Counter[str] = Counter()
        for s in summaries.values():  # one pass: counting per chat was quadratic
            if s.parent_session_id and s.is_subagent:
                subagents[s.parent_session_id] += 1
            if s.parent_session_id and s.is_approval_review:
                reviews[s.parent_session_id] += 1
        for summary in summaries.values():
            summary.subagent_count = subagents[summary.id]
            summary.approval_review_count = reviews[summary.id]
        return summaries

    def _finish(
        self,
        native_id: str,
        summary: SessionSummary,
        meta: dict,
        row: dict,
        names: dict,
        archived_path: bool,
        parents: dict,
    ) -> SessionSummary:
        child, parent = subagent_parent(meta, row)
        # Desktop records extended-length paths (\\?\C:\...); show the ordinary form.
        cwd = str(row.get("cwd") or meta.get("cwd") or summary.cwd or "").removeprefix("\\\\?\\")
        summary.cwd, summary.project = cwd, _project(cwd, native_id)
        summary.title = str(
            row.get("name") or names.get(native_id) or row.get("title") or summary.title
        ).strip()
        summary.created_at = _row_time(row, "created_at") or summary.created_at
        recency = _row_time(row, "recency_at")
        summary.updated_at = (
            max(filter(None, (recency, summary.updated_at)), default=None)
            if recency
            else (_row_time(row, "updated_at") or summary.updated_at)
        )
        summary.is_approval_review = is_approval_review(meta, row)
        summary.is_subagent = child and not summary.is_approval_review
        summary.client = str(row.get("originator") or meta.get("originator") or "")
        summary.is_automated = is_automated(
            "codex", summary.client, row.get("source") or meta.get("source")
        )
        if job := cadence_job(cwd):
            # File Cadence's runs under Cadence, not under its scratch folders.
            summary.project = ProjectRef(id=job[0], name=_project(job[0], "").name, path=job[0])
            summary.is_automated = True
        if summary.is_automated:
            summary.automation = describe("codex", summary.client, cwd)
        summary.parent_session_id = parents.get(native_id) or parent
        summary.is_archived = bool(row.get("archived")) or archived_path
        if summary.is_archived:
            summary.run_status = "idle"
        elif summary.run_status == "running":
            # Rollouts cannot prove a crashed/closed app is still running forever.
            now = datetime.now(UTC).replace(tzinfo=None)
            if not summary.status_updated_at or not (
                -timedelta(seconds=30) <= now - summary.status_updated_at <= timedelta(minutes=10)
            ):
                summary.run_status = "unknown"
        # Real forks remain independent visible conversations.
        summary.fork_of = meta.get("forked_from_id")
        if row.get("model") and row["model"] not in summary.models:
            summary.models.append(row["model"])
        return summary

    def _overview(self) -> dict:
        db = history_db(self.root)
        if db is None:
            self._history_overview = None
            return {}
        stamp = db_stamp(db)
        if self._history_overview is None or self._history_overview[0] != stamp:
            self._history_overview = stamp, read_overview(db)
        return self._history_overview[1]

    def _history_summaries(
        self, rows: dict, known: set[str], overview: dict
    ) -> dict[str, SessionSummary]:
        """Threads that exist only in Codex's SQLite history store."""
        db = history_db(self.root)
        if db is None:
            return {}
        result = {}
        now = datetime.now(UTC).replace(tzinfo=None)
        for native_id, info in overview.items():
            if native_id in known:
                continue
            row = rows.get(native_id, {})
            last = parse_epoch_ms(info.last_ms) if info.last_ms else None
            status = "idle"
            if info.last_turn_status == "inProgress":
                fresh = last and now - last <= timedelta(minutes=10)
                status = "running" if fresh else "unknown"
            model = row.get("model")
            summary = SessionSummary(
                id=native_id,
                source="codex",
                title=str(row.get("name") or row.get("title") or "").strip() or "Untitled chat",
                created_at=parse_epoch_ms(info.first_ms) if info.first_ms else None,
                updated_at=last,
                counts_exact=False,
                run_status=status,
                status_updated_at=last,
                message_count=info.items,
                user_message_count=info.user_items,
                models=[model] if model else [],
                providers=[row["model_provider"]] if row.get("model_provider") else [],
                cwd=(cwd := str(row.get("cwd") or info.cwd)),
                project=_project(cwd, native_id),
                source_path=f"{db}{HISTORY_SEPARATOR}{native_id}",
            )
            stamp = (info.items, info.last_ms)
            exact = self._scans.get(summary.source_path, stamp)
            if exact is not None:
                summary.message_count = exact.message_count
                summary.user_message_count = exact.user_message_count
                summary.counts_exact = True
            else:
                self._scans.request(
                    summary.source_path,
                    stamp,
                    partial(_history_counts, db, native_id, summary.model_copy()),
                    priority=(info.last_ms or 0) * 1_000_000,
                )
            result[native_id] = summary
        return result

    def _history_detail(self, summary: SessionSummary) -> SessionDetail:
        db_path, _, thread_id = summary.source_path.partition(HISTORY_SEPARATOR)
        db = Path(db_path)
        key = Path(summary.source_path)
        stamp = (summary.message_count, str(summary.updated_at))
        cached = self._details.get(key)
        if cached and cached[0] == stamp:
            self._details.move_to_end(key)
            return cached[1]
        messages = build_messages(read_items(db, thread_id), thread_id)
        detail = SessionDetail(
            **{**summary.model_dump(), "counts_exact": True},
            messages=messages,
        )
        detail.message_count = len(messages)
        detail.user_message_count = sum(m.role == "user" for m in messages)
        self._details[key] = stamp, detail
        while len(self._details) > 8:
            self._details.popitem(last=False)
        return detail

    def list_sessions(self) -> list[SessionSummary]:
        with self._lock:
            return list(self._index().values())

    def _full_summary(self, path: Path, native_id: str) -> SessionSummary:
        return SessionSummary.model_validate(_build_detail(path, native_id).model_dump())

    def _read_detail(self, path: Path, native_id: str, stamp: tuple[int, int]) -> SessionDetail:
        cached = self._details.get(path)
        if cached and cached[0] == stamp:
            self._details.move_to_end(path)
            return cached[1]
        detail = _build_detail(path, native_id)
        # An opened chat is fully read anyway; remember its exact counts.
        self._scans.put(str(path), stamp, SessionSummary.model_validate(detail.model_dump()))
        if stamp[1] <= 16 * 1024 * 1024:
            self._details[path] = stamp, detail
            self._details.move_to_end(path)
            while len(self._details) > 8:
                self._details.popitem(last=False)
        return detail

    def get_session(self, session_id: str) -> SessionDetail | None:
        with self._lock:
            summaries = self._index()
            summary = summaries.get(session_id)
            if summary is None:
                return None
            path = Path(summary.source_path)
            if HISTORY_SEPARATOR in summary.source_path:
                detail = self._history_detail(summary).model_copy(deep=True)
            else:
                try:
                    detail = self._read_detail(path, session_id, _stamp(path)).model_copy(deep=True)
                except OSError:
                    return None
            for field in (
                "title",
                "created_at",
                "updated_at",
                "project",
                "cwd",
                "is_archived",
                "is_subagent",
                "is_approval_review",
                "parent_session_id",
                "subagent_count",
                "approval_review_count",
                "fork_of",
                "run_status",
                "status_updated_at",
                "client",
                "is_automated",
                "automation",
            ):
                setattr(detail, field, getattr(summary, field))
            detail.subagents = [
                s for s in summaries.values() if s.is_subagent and s.parent_session_id == session_id
            ]
            detail.approval_reviews = [
                s
                for s in summaries.values()
                if s.is_approval_review and s.parent_session_id == session_id
            ]
            return detail


def _build_detail(path: Path, native_id: str) -> SessionDetail:
    records = list(iter_jsonl(path))
    meta = next((r.get("payload") or {} for r in records if r.get("type") == "session_meta"), {})
    messages = list(_build_messages(records))
    summary = _summary(native_id, path, meta, records)
    summary.title = _first_prompt(messages) or summary.title
    summary.message_count = len(messages)
    summary.user_message_count = sum(m.role == "user" for m in messages)
    summary.models = sorted(set(summary.models) | {m.model for m in messages if m.model})
    if not summary.usage.total_tokens:
        for message in messages:
            if message.usage:
                summary.usage = summary.usage + message.usage
    return SessionDetail(**summary.model_dump(), messages=messages)


def _history_counts(db: Path, thread_id: str, base: SessionSummary) -> SessionSummary:
    messages = build_messages(read_items(db, thread_id), thread_id)
    base.message_count = len(messages)
    base.user_message_count = sum(m.role == "user" for m in messages)
    return base


def _stamp(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def _same_path(path: Path, value: Any) -> bool:
    return (
        bool(value)
        and str(path).replace("\\", "/").casefold() == str(value).replace("\\", "/").casefold()
    )


def _row_time(row: dict, field: str) -> datetime | None:
    return parse_epoch_ms(row.get(field + "_ms")) or parse_epoch_ms((row.get(field) or 0) * 1000)


def _project(cwd: str, native_id: str) -> ProjectRef | None:
    return (
        ProjectRef(
            id=cwd or native_id, name=cwd.replace("\\", "/").rstrip("/").split("/")[-1], path=cwd
        )
        if cwd
        else None
    )


def _summary(native_id: str, path: Path, meta: dict, records: list[dict]) -> SessionSummary:
    models = {str(meta["model"])} if meta.get("model") else set()
    latest = parse_iso(meta.get("timestamp"))
    usage = Usage()
    has_thread_usage = False
    for record in records:
        timestamp = _activity_time(record)
        if timestamp and (latest is None or timestamp > latest):
            latest = timestamp
        payload = record.get("payload") or {}
        if record.get("type") == "turn_context" and payload.get("model"):
            models.add(str(payload["model"]))
        total = (
            payload.get("thread_token_usage")
            if record.get("type") == "token_usage_record"
            else None
        )
        if payload.get("type") == "token_count" and not has_thread_usage:
            total = (payload.get("info") or {}).get("total_token_usage") or total
        if isinstance(total, dict):
            usage = _usage(total)
            if record.get("type") == "token_usage_record":
                has_thread_usage = True
    cwd = str(meta.get("cwd") or "")
    return SessionSummary(
        id=native_id,
        source="codex",
        title="Untitled session",
        cwd=cwd,
        project=_project(cwd, native_id),
        source_path=str(path),
        created_at=parse_iso(meta.get("timestamp")),
        updated_at=latest,
        models=sorted(models),
        providers=[str(meta.get("model_provider") or "openai")],
        usage=usage,
        run_status=_run_status(records),
        ending=_ending(records),
        status_updated_at=latest,
    )


def _run_status(records: list[dict]) -> str:
    """Recover the latest lifecycle state even when the turn start fell outside the tail."""
    status = "unknown"
    for record in records:
        kind, payload = record.get("type"), record.get("payload") or {}
        subtype = payload.get("type")
        if kind == "event_msg":
            if subtype in {"task_complete", "turn_complete", "turn_completed", "turn_aborted"}:
                status = "idle"
            elif subtype in {"task_started", "turn_started", "agent_reasoning"}:
                status = "running"
            elif subtype in {"item_started", "item_completed"}:
                item = payload.get("item") or {}
                if item.get("type") == "AgentMessage" and item.get("phase") == "final_answer":
                    status = "idle" if subtype == "item_completed" else "running"
                elif item.get("type") == "AgentMessage" and item.get("phase") == "commentary":
                    status = "running"
                elif item.get("type") in {
                    "UserMessage",
                    "Reasoning",
                    "CommandExecution",
                    "McpToolCall",
                    "FileChange",
                    "Extension",
                }:
                    status = "running"
        elif kind == "response_item":
            if subtype in {"reasoning", "function_call", "custom_tool_call"}:
                status = "running"
            elif subtype in _TOOL_OUTPUT_TYPES and status != "idle":
                # A large output can push its call/start outside the bounded tail.
                # Late results must not undo an explicit completion or abort.
                status = "running"
            elif subtype == "message":
                if payload.get("role") == "user" and _wire_context(payload) == "user":
                    status = "running"
                elif payload.get("role") == "assistant" and payload.get("phase") == "final_answer":
                    status = "idle"
    return status


def _ending(records: list[dict]) -> str:
    """How the latest turn ended when not normally (see SessionSummary.ending)."""
    ending = ""
    for record in records:
        kind, payload = record.get("type"), record.get("payload") or {}
        subtype = payload.get("type")
        if kind == "event_msg" and subtype in {"task_started", "turn_started", "user_message"}:
            ending = ""
        elif kind == "event_msg" and subtype == "turn_aborted":
            ending = "interrupted" if payload.get("reason") == "interrupted" else "stopped"
        elif kind == "event_msg" and subtype in {"task_complete", "turn_complete", "error"}:
            error = payload.get("error") if subtype != "error" else payload
            if isinstance(error, dict) or (subtype == "error" and payload.get("message")):
                message = str((error or {}).get("message") or "").lower()
                ending = "usage_limit" if "usage limit" in message else "error"
            elif subtype != "error":
                ending = ""
    return ending


def _activity_time(record: dict) -> datetime | None:
    """Ignore settings/index bookkeeping; include progress in running turns."""
    kind, payload = record.get("type"), record.get("payload") or {}
    subtype = payload.get("type")
    if kind == "token_usage_record":
        return parse_iso(record.get("timestamp"))
    if kind == "event_msg":
        if subtype in {"item_started", "item_completed"}:
            key = "started_at_ms" if subtype == "item_started" else "completed_at_ms"
            return parse_epoch_ms(payload.get(key)) or parse_iso(record.get("timestamp"))
        if subtype not in {
            "user_message",
            "agent_message",
            "agent_reasoning",
            "task_complete",
            "task_started",
            "turn_started",
            "turn_complete",
            "turn_completed",
            "turn_aborted",
            "token_count",
        }:
            return None
    elif kind == "response_item":
        if subtype == "message":
            role = payload.get("role")
            if role == "user" and _wire_context(payload) == "injected":
                return None
            kinds = (payload.get("internal_chat_message_metadata_passthrough") or {}).get(
                "content_item_kinds"
            ) or []
            if role not in {"user", "assistant"} or (
                role == "user" and kinds and not any(str(k).startswith("user.") for k in kinds)
            ):
                return None
    else:
        return None
    return parse_iso(record.get("timestamp"))


def _wire_context(payload: dict) -> str:
    kinds = (payload.get("internal_chat_message_metadata_passthrough") or {}).get(
        "content_item_kinds"
    ) or []
    if kinds:
        return "user" if any(str(k).startswith("user.") for k in kinds) else "injected"
    text = _flatten_content(payload.get("content")).lstrip()
    if text.startswith(
        (
            "<environment_context>",
            "<recommended_plugins>",
            "<user_instructions>",
            "<permissions instructions>",
        )
    ):
        return "injected"
    if text.startswith("# Files mentioned by the user:"):
        return "attachments"
    return "user"


def _turns(records: list[dict]) -> list[str]:
    current = "legacy"
    turns = []
    for record in records:
        payload = record.get("payload") or {}
        metadata = payload.get("internal_chat_message_metadata_passthrough") or {}
        if payload.get("turn_id"):
            current = str(payload["turn_id"])
        turns.append(str(metadata.get("turn_id") or current))
    return turns


def _build_messages(records: list[dict[str, Any]]) -> Iterable[Message]:
    """Prefer the desktop display stream per turn; fall back to CLI/wire prose."""
    turns = _turns(records)
    item_turns = {
        t
        for t, r in zip(turns, records, strict=True)
        if (r.get("payload") or {}).get("type") == "item_completed"
        and ((r.get("payload") or {}).get("item") or {}).get("type") != "ContextCompaction"
    }
    item_roles = {
        (t, ("user" if item.get("type") == "UserMessage" else "assistant"))
        for t, r in zip(turns, records, strict=True)
        for p in [r.get("payload") or {}]
        for item in [p.get("item") or {}]
        if p.get("type") == "item_completed" and item.get("type") in {"UserMessage", "AgentMessage"}
    }
    event_roles = {
        (t, ("user" if p.get("type") == "user_message" else "assistant"))
        for t, r in zip(turns, records, strict=True)
        for p in [r.get("payload") or {}]
        if p.get("type") in {"user_message", "agent_message"}
    }
    modern_usage_turns = {
        t for t, r in zip(turns, records, strict=True) if r.get("type") == "token_usage_record"
    }
    outputs = _collect_tool_outputs(records)
    messages: list[Message] = []
    pending: list[Block] = []
    started = completed = model = None
    provider = "openai"
    pending_usage = Usage()
    seen_items: set[str] = set()
    seen_requests: set[str] = set()
    seen_wire: set[str] = set()
    previous_total: dict[str, int] = {}

    def flush():
        nonlocal pending, started, completed, pending_usage
        if pending:
            messages.append(
                Message(
                    id=f"assistant-{len(messages)}",
                    role="assistant",
                    blocks=pending,
                    started_at=started,
                    completed_at=completed,
                    model=model,
                    provider=provider,
                    usage=pending_usage if pending_usage.total_tokens else None,
                )
            )
        pending, started, completed, pending_usage = [], None, None, Usage()

    def add(block: Block, begin: datetime | None, end: datetime | None = None):
        nonlocal started, completed
        started = started or begin
        completed = end or begin or completed
        pending.append(block)

    for turn, record in zip(turns, records, strict=True):
        kind = record.get("type")
        payload = record.get("payload") or {}
        subtype = payload.get("type")
        timestamp = parse_iso(record.get("timestamp"))
        if kind == "session_meta":
            model = payload.get("model") or model
            provider = str(payload.get("model_provider") or provider)
        elif kind == "turn_context":
            model = payload.get("model") or model
        elif kind == "token_usage_record" or subtype == "token_count":
            raw = None
            if kind == "token_usage_record":
                request = str(payload.get("response_id") or "")
                if request and request in seen_requests:
                    continue
                if request:
                    seen_requests.add(request)
                raw = payload.get("usage")
            else:
                total = (payload.get("info") or {}).get("total_token_usage")
                if isinstance(total, dict):
                    delta = {
                        k: max(0, v - previous_total.get(k, 0))
                        for k, v in total.items()
                        if isinstance(v, int)
                    }
                    previous_total = total
                    if turn not in modern_usage_turns:
                        raw = delta
            if isinstance(raw, dict):
                usage = _usage(raw)
                if pending:
                    pending_usage = pending_usage + usage
                elif messages and messages[-1].role == "assistant":
                    messages[-1].usage = (messages[-1].usage or Usage()) + usage
                else:
                    pending_usage = pending_usage + usage
        elif subtype in {"task_complete", "turn_aborted"}:
            flush()
        elif subtype == "item_completed" and turn in item_turns:
            item = payload.get("item") or {}
            item_id = str(item.get("id") or "")
            if item_id and item_id in seen_items:
                continue
            if item_id:
                seen_items.add(item_id)
            item_type = item.get("type")
            begin = (
                parse_epoch_ms(payload.get("started_at_ms"))
                or parse_epoch_ms(payload.get("completed_at_ms"))
                or timestamp
            )
            end = parse_epoch_ms(payload.get("completed_at_ms")) or begin
            text = _flatten_content(item.get("content"))
            if item_type == "UserMessage":
                flush()
                if text:
                    messages.append(
                        Message(
                            id=item_id or f"user-{len(messages)}",
                            role="user",
                            blocks=[TextBlock(text=text)],
                            started_at=begin,
                            completed_at=end,
                        )
                    )
            elif item_type == "AgentMessage":
                if text:
                    add(TextBlock(text=text), begin, end)
                    flush()
            elif item_type == "Reasoning":
                block = _thinking(
                    _flatten_content(item.get("summary_text"))
                    or _flatten_content(item.get("raw_content"))
                )
                if block:
                    add(block, begin, end)
            elif item_type != "ContextCompaction":
                add(_item_tool(item), begin, end)
        elif kind == "event_msg" and turn not in item_turns:
            if subtype == "user_message":
                flush()
                text = str(payload.get("message") or "").strip()
                if text:
                    messages.append(
                        Message(
                            id=f"user-{len(messages)}",
                            role="user",
                            blocks=[TextBlock(text=text)],
                            started_at=timestamp,
                        )
                    )
            elif subtype == "agent_message":
                text = str(payload.get("message") or "").strip()
                if text:
                    add(TextBlock(text=text), timestamp)
                    flush()
            elif subtype == "agent_reasoning":
                block = _thinking(str(payload.get("text") or ""))
                if block:
                    add(block, timestamp)
        elif kind == "response_item":
            if subtype in _TOOL_CALL_TYPES and turn not in item_turns:
                add(_tool_block(payload, outputs), timestamp)
            elif subtype == "message":
                role = payload.get("role")
                context = _wire_context(payload) if role == "user" else "user"
                if context == "injected":
                    continue
                if context == "attachments":
                    flush()
                    messages.append(
                        Message(
                            id=str(payload.get("id") or f"attachments-{len(messages)}"),
                            role="info",
                            blocks=[TextBlock(text=_flatten_content(payload.get("content")))],
                            started_at=timestamp,
                        )
                    )
                    continue
                if (turn, role) in item_roles or (turn, role) in event_roles:
                    continue
                wire_id = str(payload.get("id") or "")
                if wire_id and wire_id in seen_wire:
                    continue
                if wire_id:
                    seen_wire.add(wire_id)
                metadata = payload.get("internal_chat_message_metadata_passthrough") or {}
                content_kinds = metadata.get("content_item_kinds") or []
                if (
                    role == "user"
                    and content_kinds
                    and not any(str(k).startswith("user.") for k in content_kinds)
                ):
                    continue
                text = _flatten_content(payload.get("content"))
                begin = parse_epoch_ms((metadata.get("create_time") or 0) * 1000) or timestamp
                if text and role == "user":
                    flush()
                    messages.append(
                        Message(
                            id=str(payload.get("id") or f"user-{len(messages)}"),
                            role="user",
                            blocks=[TextBlock(text=text)],
                            started_at=begin,
                        )
                    )
                elif text and role == "assistant":
                    add(TextBlock(text=text), begin)
                    flush()
            elif subtype == "reasoning" and turn not in item_turns:
                block = _thinking(_flatten_content(payload.get("summary")))
                if block:
                    add(block, timestamp)
    flush()
    yield from messages


def _usage(raw: dict) -> Usage:
    def number(key: str) -> int:
        try:
            return max(0, int(raw.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    cached, thinking = number("cached_input_tokens"), number("reasoning_output_tokens")
    return Usage(
        input_tokens=max(0, number("input_tokens") - cached),
        cached_tokens=cached,
        output_tokens=max(0, number("output_tokens") - thinking),
        thinking_tokens=thinking,
    )


def _collect_tool_outputs(records: list[dict]) -> dict[str, str]:
    return {
        str(p["call_id"]): trim_tool_output(_flatten_content(p.get("output")))
        for r in records
        if r.get("type") == "response_item"
        for p in [r.get("payload") or {}]
        if p.get("type") in _TOOL_OUTPUT_TYPES and p.get("call_id")
    }


def _status(value: Any, has_output: bool = True) -> str:
    status = str(value or ("completed" if has_output else "pending")).lower()
    if status in {"failed", "error"}:
        return "error"
    if status in {"pending", "running", "in_progress"}:
        return "running" if status == "in_progress" else status
    return "completed"


def _tool_block(payload: dict, outputs: dict[str, str]) -> ToolUseBlock:
    name, call_id = str(payload.get("name") or "tool"), str(payload.get("call_id") or "")
    output = outputs.get(call_id, "")
    raw = payload.get("arguments") or payload.get("input") or ""
    try:
        arguments = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        arguments = {"raw": raw}
    if not isinstance(arguments, dict):
        arguments = {"raw": arguments}
    short_name = name.rsplit(".", 1)[-1]
    if short_name in {"exec", "exec_command", "shell", "shell_command", "local_shell"}:
        command = arguments.get("cmd") or arguments.get("command") or arguments.get("raw") or raw
        detail = CommandDetail(command=str(command), output=output)
    elif short_name in {"apply_patch", "edit"}:
        detail = FileEditDetail(path="", unified_diff=str(raw))
    else:
        detail = GenericDetail(input=arguments, output=output)
    return ToolUseBlock(
        tool_id=call_id or None,
        name=name,
        status=_status(payload.get("status"), call_id in outputs),
        detail=detail,
    )  # type: ignore[arg-type]


def _item_tool(item: dict) -> ToolUseBlock:
    kind = item.get("type") or "Tool"
    status = _status(item.get("status"))
    name = str(item.get("tool") or kind)
    if kind == "CommandExecution":
        command = item.get("command") or ""
        if isinstance(command, list):
            command = shlex.join(str(p) for p in command)
        detail = CommandDetail(
            command=str(command),
            output=trim_tool_output(
                str(
                    item.get("aggregated_output")
                    or item.get("formatted_output")
                    or "\n".join(str(item.get(k)) for k in ("stdout", "stderr") if item.get(k))
                )
            ),
            exit_code=item.get("exit_code"),
        )
        if item.get("exit_code") not in (None, 0):
            status = "error"
    elif kind == "FileChange":
        changes = item.get("changes") or {}
        detail = FileEditDetail(
            path=", ".join(changes),
            unified_diff="\n".join(
                str(v.get("unified_diff") or v.get("diff") or v.get("content") or "")
                for v in changes.values()
                if isinstance(v, dict)
            ),
        )
    elif kind == "McpToolCall":
        if item.get("server"):
            name = f"{item['server']}.{name}"
        result = item.get("result") or {}
        detail = GenericDetail(
            input=item.get("arguments") or {},
            output=trim_tool_output(_flatten_content(result.get("content"))),
        )
        if result.get("isError"):
            status = "error"
    elif kind == "Extension":
        extension = str(item.get("kind") or "Extension")
        action = item.get("action") or {}
        action = action if isinstance(action, dict) else {}
        operation = str(action.get("type") or "")
        actions = {
            "search": "Search",
            "openPage": "Open page",
            "findInPage": "Find in page",
            "screenshot": "Screenshot",
        }
        name = (
            f"Web · {actions.get(operation, operation or 'Search')}"
            if extension == "web.search"
            else f"{extension}{' · ' + operation if operation else ''}"
        )
        detail = GenericDetail(
            input={k: v for k, v in item.items() if k not in {"type", "id", "results"}},
            output=trim_tool_output(json.dumps(item["results"], ensure_ascii=False))
            if item.get("results")
            else "",
        )
    else:
        detail = GenericDetail(input={k: v for k, v in item.items() if k not in {"type", "id"}})
    duration = item.get("duration") or {}
    duration_ms = (
        int((duration.get("secs", 0) + duration.get("nanos", 0) / 1e9) * 1000)
        if isinstance(duration, dict) and duration
        else None
    )
    return ToolUseBlock(
        tool_id=item.get("id"),
        name=name,
        status=status,
        duration_ms=duration_ms,
        detail=detail,
    )  # type: ignore[arg-type]


def _thinking(text: str) -> ThinkingBlock | None:
    text = text.strip()
    if not text:
        return None
    match = _CAPTION_RE.match(text)
    if match:
        return ThinkingBlock(
            subject=match.group("caption").strip(), text=match.group("body").strip()
        )
    if text.startswith("**") and text.endswith("**"):
        return ThinkingBlock(subject=text.strip("*").strip(), text="")
    return ThinkingBlock(text=text)


def _flatten_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(text for item in content if (text := _flatten_content(item)))
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
        if content.get("type") in {"image", "input_image", "localImage"}:
            return "[Attached image]"
    return ""


def _first_prompt(messages: list[Message]) -> str:
    return next(
        (
            m.text.strip().splitlines()[0][:120]
            for m in messages
            if m.role == "user" and m.text.strip()
        ),
        "",
    )
