"""Read Codex's paginated thread history.

Codex Desktop migrated history from per-thread ``rollout-*.jsonl`` files into
``thread_history_<n>.sqlite`` (migration ``legacy_to_paginated_v1``) and then
removed most of the rollout files. On the reference install 1,002 of 1,138
indexed threads exist only here, so a rollout-only reader silently loses most of
the user's Codex history.

Each thread is a sequence of typed items (``userMessage``, ``agentMessage``,
``reasoning``, ``commandExecution``, ``fileChange``, ``webSearch``,
``mcpToolCall``, ...) grouped into turns. The database is opened read-only and
includes its WAL so running chats stay current.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ccsweb.models import (
    Block,
    CommandDetail,
    FileEditDetail,
    FileReadDetail,
    GenericDetail,
    Message,
    SearchDetail,
    SubagentDetail,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
)
from ccsweb.sources.trim import trim_tool_output
from ccsweb.util.time import parse_epoch_ms

#: Marks a ``source_path`` that addresses a thread inside the history database.
SEPARATOR = "#thread="


@dataclass
class ThreadOverview:
    items: int
    user_items: int
    first_ms: int | None
    last_ms: int | None
    last_turn_status: str | None = None
    #: Threads kept only here have no metadata row; their first command says where they ran.
    cwd: str = ""


def history_db(root: Path) -> Path | None:
    databases = sorted(
        (
            p
            for p in root.glob("thread_history_*.sqlite")
            if re.fullmatch(r"thread_history_\d+", p.stem)
        ),
        key=lambda p: int(p.stem.rsplit("_", 1)[1]),
        reverse=True,
    )
    return databases[0] if databases else None


def db_stamp(path: Path) -> tuple:
    """Changes whenever the database or its WAL is written."""
    parts = []
    for candidate in (path, path.with_name(path.name + "-wal")):
        try:
            stat = candidate.stat()
            parts.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append(None)
    return tuple(parts)


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)


def read_overview(path: Path) -> dict[str, ThreadOverview]:
    try:
        with closing(_connect(path)) as db:
            overview = {
                row[0]: ThreadOverview(row[1], row[2] or 0, row[3], row[4])
                for row in db.execute(
                    "SELECT thread_id, COUNT(*), SUM(item_type = 'userMessage'),"
                    " MIN(created_at_ms), MAX(COALESCE(completed_at_ms, created_at_ms))"
                    " FROM thread_items GROUP BY thread_id"
                )
            }
            for thread_id, status in db.execute(
                "SELECT thread_id, status FROM thread_turns t WHERE rollout_ordinal ="
                " (SELECT MAX(rollout_ordinal) FROM thread_turns WHERE thread_id = t.thread_id)"
            ):
                if thread_id in overview:
                    overview[thread_id].last_turn_status = status
            # SQLite returns the row holding MIN() for the bare column.
            for thread_id, _first, item_json in db.execute(
                "SELECT thread_id, MIN(rollout_ordinal), item_json FROM thread_items"
                " WHERE item_type = 'commandExecution' GROUP BY thread_id"
            ):
                if thread_id in overview:
                    overview[thread_id].cwd = _cwd(item_json)
            return overview
    except sqlite3.Error:
        return {}


def _cwd(item_json: str) -> str:
    try:
        value = json.loads(item_json).get("cwd")
    except (ValueError, AttributeError):
        return ""
    return str(value).removeprefix("\\\\?\\") if isinstance(value, str) else ""


def read_items(path: Path, thread_id: str) -> list[tuple[str, str, int | None]]:
    """``(item_type, item_json, created_at_ms)`` in transcript order."""
    try:
        with closing(_connect(path)) as db:
            return list(
                db.execute(
                    "SELECT item_type, item_json, COALESCE(started_at_ms, created_at_ms)"
                    " FROM thread_items WHERE thread_id = ? ORDER BY rollout_ordinal, rowid",
                    (thread_id,),
                )
            )
    except sqlite3.Error:
        return []


# --------------------------------------------------------------------------- #
# Transcript construction
# --------------------------------------------------------------------------- #

_IMAGE_TYPES = {"image", "localImage", "input_image"}


def _user_text(item: dict) -> str:
    parts = []
    images = 0
    for part in item.get("content") or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") in _IMAGE_TYPES:
            images += 1
        elif isinstance(part.get("text"), str) and part["text"].strip():
            parts.append(part["text"].strip())
    if images:
        parts.append(f"[{images} attached image{'s' if images > 1 else ''}]")
    return "\n\n".join(parts)


def build_messages(rows: list[tuple[str, str, int | None]], thread_id: str) -> list[Message]:
    messages: list[Message] = []
    blocks: list[Block] = []
    started = None
    index = 0

    def flush() -> None:
        nonlocal blocks, started, index
        if blocks:
            messages.append(
                Message(
                    id=f"{thread_id}-a{index}",
                    role="assistant",
                    blocks=blocks,
                    started_at=parse_epoch_ms(started) if started else None,
                    provider="openai",
                )
            )
            index += 1
        blocks, started = [], None

    for kind, raw, created in rows:
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if kind == "userMessage":
            flush()
            text = _user_text(item)
            if text:
                messages.append(
                    Message(
                        id=str(item.get("id") or f"{thread_id}-u{index}"),
                        role="user",
                        blocks=[TextBlock(text=text)],
                        started_at=parse_epoch_ms(created) if created else None,
                    )
                )
                index += 1
            continue
        if kind == "contextCompaction":
            flush()
            messages.append(
                Message(
                    id=str(item.get("id") or f"{thread_id}-c{index}"),
                    role="info",
                    blocks=[TextBlock(text="Context compacted")],
                    started_at=parse_epoch_ms(created) if created else None,
                )
            )
            index += 1
            continue
        block = _block(kind, item)
        if block is None:
            continue
        if started is None:
            started = created
        blocks.append(block)
    flush()
    return messages


def _status(value: Any) -> str:
    value = str(value or "").lower()
    if value in {"failed", "error", "declined"}:
        return "error"
    if value in {"inprogress", "in_progress", "running", "pending"}:
        return "running"
    return "completed"


def _block(kind: str, item: dict) -> Block | None:
    if kind == "agentMessage":
        text = str(item.get("text") or "").strip()
        return TextBlock(text=text) if text else None
    if kind == "plan":
        text = str(item.get("text") or "").strip()
        return TextBlock(text=text) if text else None
    if kind == "reasoning":
        summary = [str(s).strip() for s in item.get("summary") or [] if str(s).strip()]
        content = [str(s).strip() for s in item.get("content") or [] if str(s).strip()]
        if not summary and not content:
            return None
        subject = summary[0].strip("*").strip() if summary else None
        body = "\n\n".join([*summary[1:], *content]) if summary else "\n\n".join(content)
        return ThinkingBlock(subject=subject, text=body)
    if kind == "commandExecution":
        exit_code = item.get("exitCode")
        status = _status(item.get("status"))
        if exit_code not in (None, 0):
            status = "error"
        return ToolUseBlock(
            tool_id=item.get("id"),
            name="Shell",
            status=status,
            duration_ms=item.get("durationMs"),
            detail=CommandDetail(
                command=_command(item),
                output=trim_tool_output(str(item.get("aggregatedOutput") or "")),
                exit_code=exit_code,
            ),
        )
    if kind == "fileChange":
        changes = [c for c in item.get("changes") or [] if isinstance(c, dict)]
        paths = [str(c.get("path") or "") for c in changes]
        diff = "\n".join(
            f"--- {c.get('path')}\n+++ {c.get('path')}\n{c.get('diff') or ''}" for c in changes
        )
        return ToolUseBlock(
            tool_id=item.get("id"),
            name="Edit",
            status=_status(item.get("status")),
            detail=FileEditDetail(path=", ".join(paths), unified_diff=diff),
        )
    if kind == "webSearch":
        action = item.get("action") if isinstance(item.get("action"), dict) else {}
        queries = action.get("queries") or ([item["query"]] if item.get("query") else [])
        results = [r for r in item.get("results") or [] if isinstance(r, dict)]
        output = "\n".join(
            f"- {r.get('title') or r.get('url')}  {r.get('url') or ''}".rstrip() for r in results
        )
        operation = {"openPage": "Open page", "findInPage": "Find in page"}.get(
            str(action.get("type") or ""), "Search"
        )
        query = " | ".join(str(q) for q in queries) or str(action.get("url") or "")
        return ToolUseBlock(
            tool_id=item.get("id"),
            name=f"Web · {operation}",
            detail=SearchDetail(query=query, output=trim_tool_output(output)),
        )
    if kind == "mcpToolCall":
        result = item.get("result") if isinstance(item.get("result"), dict) else {}
        output = "\n".join(
            str(c.get("text"))
            for c in result.get("content") or []
            if isinstance(c, dict) and c.get("text")
        )
        if not output and item.get("error"):
            output = json.dumps(item["error"], ensure_ascii=False)
        status = (
            "error" if result.get("isError") or item.get("error") else _status(item.get("status"))
        )
        return ToolUseBlock(
            tool_id=item.get("id"),
            name=f"{item.get('server') or 'mcp'}.{item.get('tool') or 'tool'}",
            status=status,
            duration_ms=item.get("durationMs"),
            detail=GenericDetail(
                input=item.get("arguments") if isinstance(item.get("arguments"), dict) else {},
                output=trim_tool_output(output),
            ),
        )
    if kind == "imageView":
        return ToolUseBlock(
            tool_id=item.get("id"),
            name="View image",
            detail=FileReadDetail(path=str(item.get("path") or ""), content="[image]"),
        )
    if kind == "collabAgentToolCall":
        tool = str(item.get("tool") or "")
        receivers = [str(r) for r in item.get("receiverThreadIds") or []]
        if tool == "spawnAgent":
            return ToolUseBlock(
                tool_id=item.get("id"),
                name="Spawn agent",
                status=_status(item.get("status")),
                detail=SubagentDetail(
                    agent_type=str(item.get("model") or ""),
                    description=(str(item.get("prompt") or "").strip().splitlines() or [""])[0][
                        :120
                    ],
                    prompt=str(item.get("prompt") or ""),
                    child_session_id=receivers[0] if receivers else None,
                ),
            )
        label = {
            "wait": "Wait for agents",
            "sendInput": "Message agent",
            "closeAgent": "Close agent",
            "resumeAgent": "Resume agent",
        }.get(tool, f"Agent · {tool}")
        return ToolUseBlock(
            tool_id=item.get("id"),
            name=label,
            status=_status(item.get("status")),
            detail=GenericDetail(
                input={k: v for k, v in item.items() if k in {"prompt", "receiverThreadIds"} and v},
            ),
        )
    if kind == "functionCallOutput":
        name = str(item.get("name") or "tool")
        namespace = item.get("namespace")
        return ToolUseBlock(
            tool_id=item.get("id"),
            name=f"{namespace}.{name}" if namespace else name,
            detail=GenericDetail(output=trim_tool_output(str(item.get("output") or ""))),
        )
    # subAgentActivity, sleep and unknown bookkeeping items carry no transcript content.
    return None


def _command(item: dict) -> str:
    actions = item.get("commandActions") or []
    for action in actions:
        if isinstance(action, dict) and action.get("command"):
            return str(action["command"])
    command = item.get("command") or ""
    # Desktop wraps commands as `"...pwsh.exe" -Command "<script>"`; show the script.
    match = re.match(
        r'^"?[^"]*?(?:pwsh|powershell|bash|sh|cmd)(?:\.exe)?"?\s+(?:-Command|-c|/c)\s+(.*)$',
        str(command),
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        script = match.group(1).strip()
        if len(script) >= 2 and script[0] == script[-1] == '"':
            script = script[1:-1]
        return script
    return str(command)
