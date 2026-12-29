"""Claude Code adapter.

Storage is one JSONL file per session::

    ~/.claude/projects/<encoded-cwd>/<session-uuid>.jsonl

The directory name is the working directory with path separators replaced by
dashes, e.g. ``C--Users-me-Repos-app``.

Record types observed in a real store (9,193 records across 7 transcripts):

``user`` / ``assistant``
    Turns. ``message`` holds an Anthropic-format message; ``message.content`` is
    either a plain string (user prompts) or a list of ``text`` / ``thinking`` /
    ``tool_use`` blocks.
``ai-title`` / ``custom-title``
    Session titles. Written repeatedly as the title is refined, so the *last*
    one wins. Using these beats deriving a title from the first prompt.
``attachment``
    Pasted or referenced files.
``last-prompt`` / ``queue-operation`` / ``mode`` / ``system``
    Bookkeeping, ignored.

**Tool results** do not live on the assistant turn. Claude Code emits the
``tool_use`` on the assistant record and the result on the *following user*
record as ``toolUseResult``, with a matching ``tool_result`` content block
carrying the ``tool_use_id``. Results are therefore collected in a first pass
and joined by id.

**Subagents** are flagged with ``isSidechain`` on records belonging to a
delegated run, spawned by the ``Task`` tool. The reference dataset contained
neither, so that path is implemented to the documented behaviour but is not
verified against real data.
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any

from ccsweb.models import (
    Block,
    CommandDetail,
    FileEditDetail,
    FileReadDetail,
    FileWriteDetail,
    GenericDetail,
    Message,
    ProjectRef,
    SearchDetail,
    SessionDetail,
    SessionSummary,
    SubagentDetail,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
    Usage,
)
from ccsweb.sources.base import SourceAdapter, file_stamps
from ccsweb.sources.clients import describe, is_automated
from ccsweb.sources.trim import trim_tool_output
from ccsweb.util.jsonio import iter_jsonl, read_json
from ccsweb.util.time import parse_iso

_TURN_TYPES = {"user", "assistant"}
_TITLE_TYPES = ("custom-title", "ai-title")

_READ_TOOLS = {"Read", "NotebookRead"}
_WRITE_TOOLS = {"Write"}
_EDIT_TOOLS = {"Edit", "MultiEdit", "NotebookEdit"}
_COMMAND_TOOLS = {"Bash", "PowerShell", "BashOutput"}
_SEARCH_TOOLS = {"Glob", "Grep", "WebSearch", "WebFetch", "ToolSearch"}
_TASK_TOOLS = {"Task", "Agent"}


class ClaudeAdapter(SourceAdapter):
    source_id = "claude"
    display_name = "Claude Code"

    @staticmethod
    def default_root() -> Path:
        return Path.home() / ".claude"

    @property
    def _projects(self) -> Path:
        return self.root / "projects"

    def is_available(self) -> bool:
        return self._projects.is_dir()

    def watch_paths(self) -> list[Path]:
        return [self._projects]

    def is_relevant(self, path: Path) -> bool:
        return path.suffix in (".jsonl", ".json")

    def __init__(self, root: Path | None = None) -> None:
        super().__init__(root)
        self._lock = RLock()
        #: path -> ((mtime_ns, size), scan). Transcripts are append-only, so an
        #: unchanged stamp means an unchanged scan; this keeps relisting cheap.
        self._scans: dict[Path, tuple[tuple[int, int], _Scan | None, _Resume | None]] = {}

    #: "running" turns "unknown" 3 min after the last write and "idle" after 30 (see
    #: ``_run_status``), so a chat's row can change for 30 min without a write. The
    #: file can be written a little after its last timestamped record: a margin.
    status_window = 35 * 60.0

    def stamp(self) -> tuple | None:
        if not self._projects.is_dir():
            return ()
        return file_stamps(
            [*self._projects.glob("*/*.jsonl"), *self._projects.glob("*/*/subagents/*")]
        )

    def _transcripts(self) -> list[Path]:
        if not self._projects.is_dir():
            return []
        return sorted(self._projects.glob("*/*.jsonl"), reverse=True)

    def _subagent_transcripts(self) -> list[Path]:
        """Delegated runs: ``<project>/<parent-session>/subagents/agent-<id>.jsonl``."""
        if not self._projects.is_dir():
            return []
        return sorted(self._projects.glob("*/*/subagents/agent-*.jsonl"))

    def _find(self, session_id: str) -> Path | None:
        if session_id.startswith("agent-"):
            for path in self._projects.glob(f"*/*/subagents/{session_id}.jsonl"):
                return path
            return None
        for path in self._projects.glob(f"*/{session_id}.jsonl"):
            return path
        return None

    def _cached_scan(self, path: Path) -> _Scan | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._scans.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        scan, resume = _scan_growing(path, cached[2] if cached else None)
        if scan is not None:
            scan.modified_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC).replace(tzinfo=None)
        self._scans[path] = stamp, scan, resume
        return scan

    # ------------------------------------------------------------------ #

    def list_sessions(self) -> list[SessionSummary]:
        """List one entry per *conversation*, not per transcript file.

        Claude Code writes a brand-new file every time a session is resumed or
        forked, and each file contains the entire prior history. On the
        reference store that turned a single conversation into seven sessions of
        963-1294 turns, all sharing the same first-message uuid and each a
        near-prefix of the next. Transcripts are grouped by that root uuid and
        only the longest is listed; the rest are attached as forks.

        Delegated runs live in a ``subagents`` folder beside their parent and are
        returned as subagent sessions so they attach to the chat that spawned them.
        """
        with self._lock:
            return self._list()

    def _list(self) -> list[SessionSummary]:
        transcripts = self._transcripts()
        subagents = self._subagent_transcripts()
        live = set(transcripts) | set(subagents)
        self._scans = {p: v for p, v in self._scans.items() if p in live}

        scans: list[tuple[str, _Scan]] = []
        for path in transcripts:
            scan = self._cached_scan(path)
            if scan is not None:
                scans.append((str(path), scan))

        children: dict[str, list[SessionSummary]] = {}
        for path in subagents:
            scan = self._cached_scan(path)
            if scan is None:
                continue
            parent = path.parent.parent.name
            summary = self._summary(path, scan)
            meta = read_json(path.with_name(path.stem + ".meta.json")) or {}
            if isinstance(meta, dict):
                description = str(meta.get("description") or "").strip()
                if description:
                    summary.title = description
                if meta.get("finished") and summary.run_status == "running":
                    summary.run_status = "idle"
            summary.is_subagent = True
            summary.parent_session_id = parent
            children.setdefault(parent, []).append(summary)

        lineages: dict[str, list[tuple[str, _Scan]]] = {}
        for path_str, scan in scans:
            key = scan.root_uuid or path_str
            lineages.setdefault(key, []).append((path_str, scan))

        sessions: list[SessionSummary] = []
        for members in lineages.values():
            # Longest transcript wins: it contains the others' history.
            members.sort(key=lambda m: m[1].turns, reverse=True)
            primary_path, primary = members[0]
            primary_id = Path(primary_path).stem

            summary = self._summary(Path(primary_path), primary, fork_count=len(members) - 1)
            sessions.append(summary)
            for fork_path, fork_scan in members[1:]:
                fork = self._summary(Path(fork_path), fork_scan)
                fork.is_fork = True
                fork.fork_of = primary_id
                sessions.append(fork)

        by_id = {s.id: s for s in sessions}
        for parent, runs in children.items():
            if parent in by_id:
                by_id[parent].subagent_count = len(runs)
            sessions.extend(runs)
        return sessions

    def _summary(self, path: Path, scan: _Scan, fork_count: int = 0) -> SessionSummary:
        return SessionSummary(
            id=path.stem,
            source=self.source_id,
            title=scan.title,
            project=_project_ref(path.parent, scan.cwd),
            cwd=scan.cwd,
            created_at=scan.first_at,
            updated_at=scan.last_at,
            message_count=scan.turns,
            user_message_count=scan.user_turns,
            models=sorted(scan.models),
            usage=scan.usage,
            is_subagent=False,
            fork_count=fork_count,
            run_status=_run_status(scan),
            status_updated_at=scan.last_at,
            ending=scan.ending,
            source_path=str(path),
            client=scan.client,
            is_automated=is_automated(self.source_id, scan.client),
            automation=describe(self.source_id, scan.client, scan.cwd)
            if is_automated(self.source_id, scan.client)
            else "",
        )

    def get_session(self, session_id: str) -> SessionDetail | None:
        path = self._find(session_id)
        if path is None:
            return None

        records = list(iter_jsonl(path))
        results = _collect_tool_results(records)
        messages = list(_build_messages(records, results))

        scan = _scan(path, records)
        listing = self.list_sessions()
        forks = [s for s in listing if s.is_fork and s.fork_of == session_id]
        own = next((s for s in listing if s.id == session_id), None)
        subagents = [s for s in listing if s.is_subagent and s.parent_session_id == session_id]
        # Link each Agent/Task call to the transcript it produced.
        by_tool = {}
        for child in subagents:
            source = Path(child.source_path)
            meta = read_json(source.with_name(source.stem + ".meta.json"))
            if isinstance(meta, dict) and meta.get("toolUseId"):
                by_tool[str(meta["toolUseId"])] = child.id
        for message in messages:
            for block in message.blocks:
                if block.kind == "tool_use" and isinstance(block.detail, SubagentDetail):
                    block.detail.child_session_id = by_tool.get(block.tool_id or "")
        # Same requestId dedupe as the scan — see _scan.
        usage = Usage()
        counted: set[str] = set()
        for message in messages:
            if message.usage is None:
                continue
            key = message.request_id or message.id
            if key and key in counted:
                continue
            if key:
                counted.add(key)
            usage = usage + message.usage

        return SessionDetail(
            id=session_id,
            source=self.source_id,
            title=own.title if own else (scan.title if scan else session_id),
            project=_project_ref(path.parent, scan.cwd if scan else ""),
            cwd=scan.cwd if scan else "",
            created_at=scan.first_at if scan else None,
            updated_at=scan.last_at if scan else None,
            message_count=scan.turns if scan else len(messages),
            user_message_count=scan.user_turns if scan else 0,
            models=sorted({m.model for m in messages if m.model}),
            usage=usage,
            fork_count=len(forks),
            source_path=str(path),
            messages=messages,
            forks=forks,
            subagents=subagents,
            subagent_count=len(subagents),
            is_subagent=own.is_subagent if own else False,
            parent_session_id=own.parent_session_id if own else None,
            run_status=own.run_status if own else "unknown",
            status_updated_at=own.status_updated_at if own else None,
            client=scan.client if scan else "",
            is_automated=own.is_automated if own else False,
            automation=own.automation if own else "",
        )


# ---------------------------------------------------------------------- #
# Cheap scan for the list view
# ---------------------------------------------------------------------- #


class _Scan:
    __slots__ = (
        "title",
        "cwd",
        "turns",
        "user_turns",
        "models",
        "usage",
        "first_at",
        "last_at",
        "root_uuid",
        "last_kind",
        "last_stop",
        "modified_at",
        "client",
        "ending",
    )

    def __init__(self) -> None:
        self.title = ""
        self.cwd = ""
        self.turns = 0
        self.user_turns = 0
        #: uuid of the first turn. Shared by every transcript descended from the
        #: same original conversation, which is what makes fork grouping possible.
        self.root_uuid = ""
        self.models: set[str] = set()
        self.usage = Usage()
        self.first_at = None
        self.last_at = None
        #: Last turn's record type and the assistant's stop reason, for run status.
        self.last_kind = ""
        self.last_stop = ""
        self.modified_at = None
        #: ``entrypoint``: the app that started the session.
        self.client = ""
        #: How the latest turn ended, when not normally (see SessionSummary.ending).
        self.ending = ""


class _Scanner:
    """A transcript scan that can carry on from where it stopped as the file grows."""

    __slots__ = ("scan", "first_prompt", "counted", "seen")

    def __init__(self) -> None:
        self.scan = _Scan()
        self.first_prompt = ""
        #: Claude Code splits one API response across several assistant records and
        #: repeats the identical usage object on each. Counting per record inflated
        #: the reference transcript 3.3x (776,718 vs 235,336 real output tokens), so
        #: usage is counted once per requestId.
        self.counted: set[str] = set()
        self.seen = False

    def feed(self, record: dict[str, Any]) -> None:
        scan = self.scan
        self.seen = True
        kind = record.get("type")

        if kind in _TITLE_TYPES:
            # Titles are rewritten as they are refined; keep the newest.
            scan.title = str(record.get("customTitle") or record.get("aiTitle") or "")
            return

        if kind not in _TURN_TYPES:
            return

        scan.turns += 1
        if kind == "user" and _is_human_prompt(record):
            scan.user_turns += 1
            scan.ending = _prompt_ending(record)
        elif kind == "user" and _prompt_ending(record):
            scan.ending = "interrupted"
        elif kind == "assistant":
            scan.ending = _assistant_ending(record)
        if not scan.root_uuid and record.get("uuid"):
            scan.root_uuid = str(record["uuid"])
        if not scan.cwd and record.get("cwd"):
            scan.cwd = str(record["cwd"])
        if not scan.client and record.get("entrypoint"):
            scan.client = str(record["entrypoint"])

        stamp = parse_iso(record.get("timestamp"))
        if stamp:
            if scan.first_at is None:
                scan.first_at = stamp
            scan.last_at = stamp

        message = record.get("message")
        scan.last_kind = kind
        scan.last_stop = str(message.get("stop_reason") or "") if isinstance(message, dict) else ""
        if not isinstance(message, dict):
            return
        if model := message.get("model"):
            scan.models.add(str(model))
        request_id = str(record.get("requestId") or message.get("id") or "")
        if not (request_id and request_id in self.counted):
            if request_id:
                self.counted.add(request_id)
            usage = _parse_usage(message.get("usage"))
            if usage is not None:
                scan.usage = scan.usage + usage

        if not self.first_prompt and kind == "user" and not record.get("isMeta"):
            text = _plain_text(message.get("content"))
            if text:
                self.first_prompt = text.splitlines()[0][:120]

    def copy(self) -> _Scanner:
        twin = _Scanner()
        twin.scan = _copy_scan(self.scan)
        twin.first_prompt = self.first_prompt
        twin.counted = set(self.counted)
        twin.seen = self.seen
        return twin

    def result(self) -> _Scan | None:
        if not self.seen:
            return None
        scan = _copy_scan(self.scan)
        if not scan.title:
            scan.title = self.first_prompt or "Untitled session"
        return scan


def _copy_scan(scan: _Scan) -> _Scan:
    twin = copy.copy(scan)
    twin.models = set(scan.models)
    return twin


def _scan(path: Path, records: list[dict[str, Any]] | None = None) -> _Scan | None:
    scanner = _Scanner()
    for record in records if records is not None else iter_jsonl(path):
        scanner.feed(record)
    return scanner.result()


@dataclass
class _Resume:
    """Where a growing transcript's scan stopped."""

    head: bytes
    offset: int
    scanner: _Scanner


#: Bytes compared to tell a grown file from a rewritten one.
_HEAD_BYTES = 4096
#: Smaller transcripts are simply read again; keeping their state is not worth it.
_RESUME_FROM_BYTES = 1 << 20


def _scan_growing(path: Path, resume: _Resume | None) -> tuple[_Scan | None, _Resume | None]:
    """Scan ``path``, reading only what was appended since ``resume``.

    Agents append to the transcript they are writing every few seconds, and a
    long chat is 100-200 MB; scanning it from the top on each append read
    gigabytes an hour. A file that shrank or whose start changed is read again.
    """
    if path.suffix != ".jsonl":
        return _scan(path), None
    try:
        with open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
            size = os.fstat(handle.fileno()).st_size
            if resume is not None and head.startswith(resume.head) and size >= resume.offset:
                scanner, offset = resume.scanner, resume.offset
            else:
                scanner, offset = _Scanner(), 0
            handle.seek(offset)
            data = handle.read()
    except OSError:
        return None, None
    end = data.rfind(b"\n") + 1  # a line still being written is read again next time
    for raw in data[:end].splitlines():
        record = _record(raw)
        if record is not None:
            scanner.feed(record)
    kept = _Resume(head, offset + end, scanner) if size >= _RESUME_FROM_BYTES else None
    last = _record(data[end:])
    if last is not None:
        scanner = scanner.copy()
        scanner.feed(last)
    return scanner.result(), kept


def _record(raw: bytes) -> dict[str, Any] | None:
    text = raw.decode("utf-8", errors="replace").strip().lstrip("\ufeff")
    if not text:
        return None
    try:
        record = json.loads(text)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _prompt_ending(record: dict[str, Any]) -> str:
    """A new prompt starts a fresh turn, unless it is Claude Code's interruption marker."""
    text = _plain_text((record.get("message") or {}).get("content"))
    return "interrupted" if text.startswith("[Request interrupted by user") else ""


def _assistant_ending(record: dict[str, Any]) -> str:
    """API errors Claude Code writes as assistant records; any real reply clears them."""
    if not record.get("isApiErrorMessage"):
        return ""
    if record.get("error") == "rate_limit" or record.get("apiErrorStatus") == 429:
        return "usage_limit"
    return "error"


def _run_status(scan: _Scan) -> str:
    """Claude Code records no lifecycle events, so combine the last turn with recency.

    A transcript whose final assistant turn ended its response is idle. Anything
    else (a pending tool call, a tool result or prompt awaiting a reply) is running
    while the file is still being written, and unknown once it goes quiet.
    """
    finished = {"end_turn", "stop_sequence", "max_tokens", "refusal"}
    if scan.last_kind == "assistant" and scan.last_stop in finished:
        return "idle"
    stamp = scan.modified_at or scan.last_at
    if stamp is None:
        return "unknown"
    age = datetime.now(UTC).replace(tzinfo=None) - stamp
    if age <= timedelta(minutes=3):
        return "running"
    return "idle" if age > timedelta(minutes=30) else "unknown"


def _is_human_prompt(record: dict[str, Any]) -> bool:
    """True only for turns the person actually typed.

    Claude Code files tool *results* as ``user`` records, so counting by role
    wildly overstates human input: on the reference transcript, 497 of 515
    "user" records were tool results and only 18 were real prompts. A result is
    identified by a ``tool_result`` block in its content.
    """
    if record.get("isMeta"):
        return False
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return bool(content.strip())
    if isinstance(content, list):
        return not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return False


def _project_ref(directory: Path, cwd: str) -> ProjectRef:
    name = Path(cwd).name if cwd else directory.name
    return ProjectRef(id=directory.name, name=name, path=cwd)


# ---------------------------------------------------------------------- #
# Transcript construction
# ---------------------------------------------------------------------- #


def _collect_tool_results(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Map ``tool_use_id`` -> result payload.

    Claude Code puts the result on the user record that follows the assistant's
    tool call, so a first pass is needed before turns can be rendered.
    """
    results: dict[str, Any] = {}
    for record in records:
        if record.get("type") != "user":
            continue

        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    tool_id = block.get("tool_use_id")
                    if tool_id:
                        # Prefer the structured payload when present.
                        results[tool_id] = record.get("toolUseResult") or block.get("content")
    return results


def _build_messages(records: list[dict[str, Any]], results: dict[str, Any]) -> Iterable[Message]:
    for index, record in enumerate(records):
        kind = record.get("type")
        if kind not in _TURN_TYPES:
            continue
        if record.get("isMeta"):
            continue

        message = record.get("message")
        if not isinstance(message, dict):
            continue

        blocks = list(_build_blocks(message.get("content"), results))
        if not blocks:
            # Pure tool-result carrier — already folded into the calling turn.
            continue

        yield Message(
            id=str(record.get("uuid") or f"{kind}-{index}"),
            request_id=str(record.get("requestId") or message.get("id") or "") or None,
            role="assistant" if kind == "assistant" else "user",
            blocks=blocks,
            started_at=parse_iso(record.get("timestamp")),
            model=message.get("model"),
            provider="anthropic",
            usage=_parse_usage(message.get("usage")),
            is_sidechain=bool(record.get("isSidechain")),
        )


def _build_blocks(content: Any, results: dict[str, Any]) -> Iterable[Block]:
    if isinstance(content, str):
        text = content.strip()
        if text:
            yield TextBlock(text=text)
        return

    if not isinstance(content, list):
        return

    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")

        if kind == "text":
            text = str(block.get("text") or "").strip()
            if text:
                yield TextBlock(text=text)

        elif kind == "thinking":
            text = str(block.get("thinking") or "").strip()
            if text:
                yield ThinkingBlock(text=text)

        elif kind == "tool_use":
            yield _tool_block(block, results)

        # tool_result blocks are joined onto their tool_use and skipped here.


def _tool_block(block: dict[str, Any], results: dict[str, Any]) -> ToolUseBlock:
    name = str(block.get("name") or "tool")
    args = block.get("input") if isinstance(block.get("input"), dict) else {}
    tool_id = str(block.get("id") or "")
    raw_result = results.get(tool_id)
    output = trim_tool_output(_stringify_result(raw_result))
    is_error = isinstance(raw_result, dict) and bool(raw_result.get("is_error"))

    return ToolUseBlock(
        tool_id=tool_id or None,
        name=name,
        status="error" if is_error else "completed",
        detail=_build_detail(name, args, output, raw_result),
    )


def _build_detail(name: str, args: dict, output: str, raw: Any):
    if name in _READ_TOOLS:
        return FileReadDetail(path=str(args.get("file_path") or ""), content=output)

    if name in _WRITE_TOOLS:
        return FileWriteDetail(
            path=str(args.get("file_path") or ""),
            content=str(args.get("content") or ""),
        )

    if name in _EDIT_TOOLS:
        # MultiEdit carries a list; show the first edit and note the rest.
        edits = args.get("edits")
        if isinstance(edits, list) and edits:
            first = edits[0] if isinstance(edits[0], dict) else {}
            return FileEditDetail(
                path=str(args.get("file_path") or ""),
                old_text=str(first.get("old_string") or ""),
                new_text=str(first.get("new_string") or ""),
            )
        return FileEditDetail(
            path=str(args.get("file_path") or ""),
            old_text=str(args.get("old_string") or ""),
            new_text=str(args.get("new_string") or ""),
        )

    if name in _COMMAND_TOOLS:
        return CommandDetail(
            command=str(args.get("command") or ""),
            output=output,
        )

    if name in _TASK_TOOLS:
        return SubagentDetail(
            agent_type=str(args.get("subagent_type") or ""),
            description=str(args.get("description") or ""),
            prompt=str(args.get("prompt") or ""),
            result=output,
        )

    if name in _SEARCH_TOOLS:
        return SearchDetail(
            query=str(args.get("pattern") or args.get("query") or args.get("url") or ""),
            output=output,
        )

    return GenericDetail(input=args, output=output)


def _stringify_result(result: Any) -> str:
    """Flatten Claude Code's several tool-result shapes into text."""
    if result is None:
        return ""
    if isinstance(result, str):
        return result

    if isinstance(result, dict):
        # Bash and friends.
        if "stdout" in result or "stderr" in result:
            parts = [str(result.get("stdout") or "")]
            stderr = str(result.get("stderr") or "")
            if stderr:
                parts.append(stderr)
            return "\n".join(p for p in parts if p)
        for key in ("content", "text", "output", "result"):
            if key in result:
                return _stringify_result(result[key])
        if isinstance(result.get("file"), dict):
            return str(result["file"].get("content") or "")
        return ""

    if isinstance(result, list):
        parts = []
        for item in result:
            text = _stringify_result(item)
            if text:
                parts.append(text)
        return "\n".join(parts)

    return str(result)


def _parse_usage(usage: Any) -> Usage | None:
    """Anthropic usage, including the two separate cache counters."""
    if not isinstance(usage, dict):
        return None
    return Usage(
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cached_tokens=int(usage.get("cache_read_input_tokens") or 0),
        cache_write_tokens=max(
            0,
            int(usage.get("cache_creation_input_tokens") or 0)
            - int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0),
        ),
        cache_write_1h_tokens=int(
            (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
        ),
    )


def _plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                return str(block.get("text") or "").strip()
    return ""
