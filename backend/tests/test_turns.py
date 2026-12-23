"""Turns: real prompts start them; notifications, results and summaries do not."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from ccsweb.models import (
    CommandDetail,
    GenericDetail,
    Message,
    SessionDetail,
    SubagentDetail,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
    Usage,
)
from ccsweb.turns import build_turns, classify, header, mark_running

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _at(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


def user(i: int, text: str, at: int = 0) -> Message:
    return Message(id=f"u{i}", role="user", blocks=[TextBlock(text=text)], started_at=_at(at))


def assistant(i: int, *blocks, at: int = 0, request: str | None = None, out: int = 10) -> Message:
    return Message(
        id=f"a{i}",
        role="assistant",
        model="claude-opus-5-5",
        blocks=list(blocks),
        started_at=_at(at),
        completed_at=_at(at + 1),
        request_id=request,
        usage=Usage(input_tokens=5, output_tokens=out, cost_usd=0.01),
    )


def bash(command: str = "ls") -> ToolUseBlock:
    return ToolUseBlock(name="Bash", detail=CommandDetail(command=command))


def chat(*messages: Message) -> SessionDetail:
    return SessionDetail(id="claude:t", source="claude", title="t", messages=list(messages))


TASK = (
    "<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>toolu_1</tool-use-id>\n"
    "<status>completed</status>\n<summary>Background command finished</summary>\n"
    "<result>ok</result>\n</task-notification>"
)
DELEGATE = "Delegated task task_1 (Review the plan) in child thread thread_9 finished:\nLooks good."
COMPACTED = "This session is being continued from a previous conversation that ran out of context."
COMMAND = "<command-name>/compact</command-name>\n<command-args>keep the plan</command-args>"
AGENT = "[T3 Code: the agent in T3 thread abc (Delta) sent this message]\nPlease check the link."


def test_records_that_are_not_the_user_are_classified():
    assert classify(user(0, TASK))[0] == "task"
    assert classify(user(0, DELEGATE))[0] == "delegate"
    assert classify(user(0, COMPACTED))[0] == "compacted"
    assert classify(user(0, COMMAND))[0] == "command"
    assert classify(user(0, AGENT))[0] == "agent"
    assert classify(user(0, "<system-reminder>x</system-reminder>"))[0] == "system"
    assert classify(user(0, "fix the bug"))[0] == "prompt"


def test_one_turn_runs_from_a_prompt_to_the_next():
    turns = build_turns(
        chat(
            user(0, "fix the bug", at=0),
            assistant(1, ThinkingBlock(text="hmm"), bash(), at=1, request="r1", out=50),
            assistant(2, TextBlock(text="Looking."), bash("pytest"), at=3, request="r2"),
            user(3, TASK, at=10),
            assistant(4, TextBlock(text="Fixed it."), at=12, request="r3"),
            user(5, "thanks", at=20),
            assistant(6, TextBlock(text="Any time."), at=21, request="r4"),
        )
    )
    assert [t.prompt for t in turns] == ["fix the bug", "thanks"]
    first = turns[0]
    assert (first.first, first.last) == (0, 4)
    assert first.counts.thoughts == 1 and first.counts.tools == 2 and first.counts.events == 1
    assert [s.kind for s in first.steps] == ["thinking", "tool", "narration", "tool", "event"]
    assert first.steps[-1].event == "task_finished"
    assert first.steps[-1].tool_id == "toolu_1"
    assert first.answer == ["4.0"]
    assert first.duration_ms == 13_000
    assert first.output_tokens == 70
    assert first.status == "done"


def test_split_records_of_one_response_count_their_tokens_once():
    turns = build_turns(
        chat(
            user(0, "go"),
            assistant(1, ThinkingBlock(text="a"), request="same", out=40),
            assistant(2, TextBlock(text="done"), request="same", out=40),
        )
    )
    assert turns[0].output_tokens == 40
    assert turns[0].cost_usd == 0.01


def test_delegations_compactions_commands_and_agents():
    turns = build_turns(
        chat(
            user(0, "[Thread: Plan the hub; ref=thread_1] use this plan"),
            assistant(1, ToolUseBlock(name="Agent", detail=SubagentDetail(prompt="review"))),
            assistant(2, ToolUseBlock(name="t3_background_wait", detail=GenericDetail())),
            user(3, DELEGATE),
            assistant(4, TextBlock(text="Reviewed.")),
            user(5, COMPACTED),
            user(6, COMMAND),
            user(7, AGENT),
        )
    )
    assert [t.prompt_kind for t in turns] == ["text", "command", "agent"]
    plan = turns[0]
    assert plan.prompt == "use this plan"
    assert plan.context == [{"kind": "thread", "title": "Plan the hub", "ref": "thread_1"}]
    assert plan.counts.agents == 1 and plan.counts.waits == 1 and plan.counts.tools == 0
    assert plan.steps[-1].title == "Delegated task finished: Review the plan"
    assert plan.steps[-1].text == "Looks good."
    assert turns[1].prompt == "/compact keep the plan"
    assert turns[1].compacted_before is True
    assert turns[2].prompt == "Please check the link."
    assert turns[2].prompt_kind == "agent"


def test_work_with_no_prompt_and_interrupted_and_running_turns():
    turns = build_turns(
        chat(
            assistant(0, TextBlock(text="Resuming.")),
            user(1, "do it"),
            assistant(2, bash()),
        )
    )
    assert turns[0].prompt_kind == "none" and turns[0].answer == ["0.0"]
    assert turns[1].status == "interrupted"
    mark_running(turns, True)
    assert turns[1].status == "running"
    assert "steps" not in header(turns[1]).model_dump()


def test_outline_and_turn_pages(monkeypatch):
    from ccsweb.api import routes
    from ccsweb.api.app import create_app

    session = chat(
        *[
            message
            for i in range(20)
            for message in (user(2 * i, f"prompt {i}"), assistant(2 * i + 1, TextBlock(text="ok")))
        ]
    )
    client = TestClient(create_app(), client=("127.0.0.1", 50000))
    monkeypatch.setattr(routes._registry, "get_session", lambda _id: session)
    monkeypatch.setattr(routes._registry.index, "get", lambda _id: None)
    routes._parsed.clear()

    outline = client.get("/api/sessions/claude:t/outline")
    assert outline.status_code == 200
    body = outline.json()
    assert len(body["turns"]) == 20 and "steps" not in body["turns"][0]
    again = client.get(
        "/api/sessions/claude:t/outline", headers={"If-None-Match": outline.headers["ETag"]}
    )
    assert again.status_code == 304

    last = client.get("/api/sessions/claude:t/turns?last=3").json()
    assert last["total"] == 20 and last["start"] == 17
    assert [t["prompt"] for t in last["turns"]] == ["prompt 17", "prompt 18", "prompt 19"]
    assert sorted(int(k) for k in last["messages"]) == list(range(34, 40))

    page = client.get("/api/sessions/claude:t/turns?start=0").json()
    assert len(page["turns"]) == 16 and page["start"] == 0
    routes._parsed.clear()


def test_tail_sends_only_what_changed_at_the_end():
    from ccsweb.tail import TailState, diff

    messages = [
        user(0, "one"),
        assistant(1, TextBlock(text="a")),
        user(2, "two"),
        assistant(3, TextBlock(text="b")),
        user(4, "three"),
        assistant(5, bash()),
    ]
    state = TailState()
    first = diff(state, chat(*messages), build_turns(chat(*messages)), 10_000)
    assert [t["index"] for t in first["turns"]] == [1, 2]
    assert sorted(int(k) for k in first["messages"]) == [2, 3, 4, 5]

    assert diff(state, chat(*messages), build_turns(chat(*messages)), 10_000) is None

    grown = [*messages, assistant(6, TextBlock(text="done"))]
    update = diff(state, chat(*grown), build_turns(chat(*grown)), 10_000)
    assert [t["index"] for t in update["turns"]] == [2]
    assert list(update["messages"]) == ["6"]
    assert update["turns"][0]["answer"] == ["6.0"]

    longer = [*grown, user(7, "four")]
    update = diff(state, chat(*longer), build_turns(chat(*longer)), 10_000)
    assert [t["index"] for t in update["turns"]] == [3]
    assert update["total"] == 4
