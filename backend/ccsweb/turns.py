"""Group a transcript into turns: one prompt, the work it caused, the answer.

Tools record a chat as many small records: Claude writes one record per
thought, tool call and tool result, so a single reply can be 190 records.
Showing each record as a message buries the answer. A turn starts at a *real
prompt* and runs to the next one; everything in between is either a step
(thinking, a tool call, interim text, an injected event) or the answer (the
text after the last step).

Many "user" records are not the user. Background-task notifications, T3 Code
delegation results, compaction summaries, command output and system reminders
are classified here so they become steps or dividers instead of new turns.

Turns refer to blocks by position (``<message>.<block>``, the same refs the
lazy block endpoint uses) rather than copying them, so a page of turns is the
turn list plus the messages it covers.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from ccsweb.models import Message, SessionDetail
from ccsweb.util.time import UTCDateTime

PromptKind = Literal["text", "command", "agent", "none"]
TurnStatus = Literal["done", "running", "interrupted", "error"]
EventKind = Literal["task_finished", "delegate_finished", "compacted", "system", "error", "info"]

#: Tools that wait on background work rather than doing work.
_WAIT_TOOLS = re.compile(
    r"(^|__)(t3_background_wait|t3_thread_wait|taskoutput|bashoutput|wait_agent|wait)$", re.I
)
_AGENT_TOOLS = re.compile(r"(^|__)(agent|task|delegate_task|spawn_agent)$", re.I)

_THREAD_CHIP = re.compile(r"\[Thread: (?P<title>[^;\]]+); ref=(?P<ref>[^\]]+)\]\s*")
_SYSTEM_PREFIXES = (
    "<system-reminder>",
    "<local-command-stdout>",
    "<local-command-stderr>",
    "Caveat: ",
    "<environment_context>",
    "<user_instructions>",
    "# AGENTS.md instructions",
    "<turn_aborted>",
)


class Step(BaseModel):
    kind: Literal["thinking", "tool", "narration", "event"]
    #: ``<message>.<block>`` for blocks; ``<message>`` for whole-message events.
    ref: str
    event: EventKind | None = None
    title: str = ""
    #: For events: the text (a notification's summary or result).
    text: str = ""
    #: For task notifications: the tool call they report on.
    tool_id: str | None = None


class Counts(BaseModel):
    thoughts: int = 0
    tools: int = 0
    agents: int = 0
    waits: int = 0
    errors: int = 0
    events: int = 0


class TurnHeader(BaseModel):
    index: int
    prompt: str = ""
    prompt_kind: PromptKind = "text"
    #: ``[Thread: …]`` context the prompt referred to, as chips.
    context: list[dict] = Field(default_factory=list)
    started_at: UTCDateTime | None = None
    ended_at: UTCDateTime | None = None
    duration_ms: int | None = None
    counts: Counts = Field(default_factory=Counts)
    status: TurnStatus = "done"
    output_tokens: int = 0
    cost_usd: float | None = None
    models: list[str] = Field(default_factory=list)
    #: First and last message index the turn covers (inclusive).
    first: int = 0
    last: int = 0
    #: A compaction happened just before this turn.
    compacted_before: bool = False


class Turn(TurnHeader):
    #: Message index of the prompt, when there is one.
    prompt_ref: int | None = None
    steps: list[Step] = Field(default_factory=list)
    #: Refs of the answer's text blocks.
    answer: list[str] = Field(default_factory=list)


def _text(message: Message) -> str:
    return message.text.strip()


def classify(message: Message) -> tuple[str, str]:
    """``(kind, detail)`` for a non-assistant record.

    Kinds: ``prompt``, ``command``, ``agent`` (another agent's message),
    ``task`` (background task finished), ``delegate`` (a delegated task's
    result), ``compacted``, ``system``, ``tool_result`` (nothing to show).
    """
    text = _text(message)
    if message.role == "error":
        return "error", text
    if message.role in ("system", "info"):
        return "system", text
    if not text:
        return ("tool_result", "") if message.blocks else ("system", "")
    if text.startswith("<task-notification>"):
        return "task", text
    if text.startswith("Delegated task ") and " in child thread " in text[:400]:
        return "delegate", text
    if text.startswith("This session is being continued from a previous conversation"):
        return "compacted", text
    if text.startswith("<command-name>"):
        return "command", text
    if text.startswith("[T3 Code: the agent in T3 thread"):
        return "agent", text
    if text.startswith("Note: the T3 server restarted"):
        return "system", text
    if text.startswith(_SYSTEM_PREFIXES):
        return "system", text
    return "prompt", text


def _tag(text: str, name: str) -> str:
    match = re.search(rf"<{name}>(.*?)</{name}>", text, re.S)
    return match.group(1).strip() if match else ""


def _prompt_parts(kind: str, text: str) -> tuple[str, list[dict]]:
    if kind == "command":
        name = _tag(text, "command-name")
        args = _tag(text, "command-args")
        return f"{name} {args}".strip(), []
    if kind == "agent":
        body = text.split("]", 1)[1].strip() if "]" in text else text
        return body, []
    chips = [
        {"kind": "thread", "title": m["title"].strip(), "ref": m["ref"].strip()}
        for m in _THREAD_CHIP.finditer(text)
    ]
    return _THREAD_CHIP.sub("", text).strip(), chips


def _event(index: int, kind: str, text: str) -> Step:
    if kind == "task":
        summary = _tag(text, "summary") or "Background task finished"
        return Step(
            kind="event",
            ref=str(index),
            event="task_finished",
            title=summary,
            text=_tag(text, "result"),
            tool_id=_tag(text, "tool-use-id") or None,
        )
    if kind == "delegate":
        found = re.search(r"\(([^)]*)\) in child thread", text[:600])
        title = f"Delegated task finished: {found.group(1)}" if found else "Delegated task finished"
        return Step(
            kind="event",
            ref=str(index),
            event="delegate_finished",
            title=title,
            text=text.split(":\n", 1)[1].strip() if ":\n" in text else "",
        )
    if kind == "error":
        return Step(kind="event", ref=str(index), event="error", title=text[:200] or "Error")
    return Step(kind="event", ref=str(index), event="system", title=text[:200], text=text)


def build_turns(session: SessionDetail) -> list[Turn]:
    turns: list[Turn] = []
    compacted = False

    def start(index: int | None, kind: PromptKind, text: str, at) -> Turn:
        nonlocal compacted
        prompt, chips = _prompt_parts(kind, text) if kind != "none" else ("", [])
        turn = Turn(
            index=len(turns),
            prompt=prompt[:200],
            prompt_kind=kind,
            context=chips,
            prompt_ref=index,
            started_at=at,
            first=index if index is not None else 0,
            last=index if index is not None else 0,
            compacted_before=compacted,
        )
        compacted = False
        turns.append(turn)
        return turn

    current: Turn | None = None
    for index, message in enumerate(session.messages):
        if message.role == "assistant":
            if current is None:
                current = start(None, "none", "", message.started_at)
                current.first = index
            _add_assistant(current, index, message)
            continue
        kind, text = classify(message)
        if kind in ("prompt", "command", "agent"):
            prompt_kind = "text" if kind == "prompt" else kind
            current = start(index, prompt_kind, text, message.started_at)  # type: ignore[arg-type]
            continue
        if kind == "compacted":
            compacted = True
            continue
        if kind == "tool_result":
            if current is not None:
                current.last = index
            continue
        if current is None:
            current = start(None, "none", "", message.started_at)
            current.first = index
        step = _event(index, kind, text)
        current.steps.append(step)
        current.counts.events += 1
        if step.event == "error":
            current.counts.errors += 1
        current.last = index
        if message.started_at:
            current.ended_at = message.started_at

    for turn in turns:
        _finish(turn, session)
    return turns


def _add_assistant(turn: Turn, index: int, message: Message) -> None:
    turn.last = index
    end = message.completed_at or message.started_at
    if end and (turn.ended_at is None or end > turn.ended_at):
        turn.ended_at = end
    if turn.started_at is None:
        turn.started_at = message.started_at
    if message.model and message.model not in turn.models and message.model != "<synthetic>":
        turn.models.append(message.model)
    for block_index, block in enumerate(message.blocks):
        ref = f"{index}.{block_index}"
        if block.kind == "thinking":
            turn.steps.append(Step(kind="thinking", ref=ref))
            turn.counts.thoughts += 1
        elif block.kind == "tool_use":
            turn.steps.append(Step(kind="tool", ref=ref, title=block.name))
            name = block.name.lower()
            if _AGENT_TOOLS.search(name) or block.detail.category == "subagent":
                turn.counts.agents += 1
            elif _WAIT_TOOLS.search(name):
                turn.counts.waits += 1
            else:
                turn.counts.tools += 1
            if block.status == "error" or block.error:
                turn.counts.errors += 1
        elif block.kind == "text" and block.text.strip():
            turn.steps.append(Step(kind="narration", ref=ref))


def _finish(turn: Turn, session: SessionDetail) -> None:
    # The answer is the text after the last thing the agent did.
    answer: list[str] = []
    while turn.steps and turn.steps[-1].kind == "narration":
        answer.insert(0, turn.steps.pop().ref)
    turn.answer = answer
    if turn.started_at and turn.ended_at:
        turn.duration_ms = max(0, int((turn.ended_at - turn.started_at).total_seconds() * 1000))
    output, cost, priced = 0, 0.0, False
    seen: set[str] = set()
    for message in session.messages[turn.first : turn.last + 1]:
        if message.role != "assistant" or not message.usage:
            continue
        # Claude repeats one response's usage across its split records.
        key = message.request_id or message.id
        if key in seen:
            continue
        seen.add(key)
        output += message.usage.output_tokens
        if message.usage.cost_usd is not None:
            cost += message.usage.cost_usd
            priced = True
    turn.output_tokens = output
    turn.cost_usd = round(cost, 6) if priced else None
    if not answer and turn.steps and turn.steps[-1].kind == "tool":
        turn.status = "interrupted"
    if turn.counts.errors and not answer:
        turn.status = "error"


def mark_running(turns: list[Turn], running: bool) -> None:
    """The last turn of a chat that is still being written is running."""
    if running and turns:
        turns[-1].status = "running"


def header(turn: Turn) -> TurnHeader:
    return TurnHeader.model_validate(turn.model_dump(include=set(TurnHeader.model_fields)))
