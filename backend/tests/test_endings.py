"""How a chat's last turn ended: usage limits, errors, interruptions, stops."""

from __future__ import annotations

import json
from pathlib import Path

from ccsweb.activity import _ending, annotate
from ccsweb.models import SessionSummary
from ccsweb.sources.claude import _scan
from ccsweb.sources.codex import _ending as codex_ending
from ccsweb.sources.t3state import T3Child, T3Snapshot, T3Thread


def _user(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def _reply(text: str, **extra) -> dict:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
        **extra,
    }


def _claude(tmp_path: Path, records: list[dict]) -> str:
    path = tmp_path / "chat.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
    scan = _scan(path)
    assert scan is not None
    return scan.ending


def test_claude_usage_limit_and_recovery(tmp_path):
    limit = _reply("You've hit your 5-hour limit", isApiErrorMessage=True, error="rate_limit")
    assert _claude(tmp_path, [_user("go"), limit]) == "usage_limit"
    # A later prompt and a real reply clear it.
    assert _claude(tmp_path, [_user("go"), limit, _user("again"), _reply("done")]) == ""


def test_claude_api_error_and_interruption(tmp_path):
    error = _reply("API Error: 500", isApiErrorMessage=True, apiErrorStatus=500)
    assert _claude(tmp_path, [_user("go"), error]) == "error"
    interrupted = _user("[Request interrupted by user for tool use]")
    assert _claude(tmp_path, [_user("go"), _reply("working"), interrupted]) == "interrupted"


def _event(kind: str, **payload) -> dict:
    return {"type": "event_msg", "payload": {"type": kind, **payload}}


def test_codex_endings():
    assert codex_ending([_event("task_started"), _event("turn_aborted", reason="interrupted")]) == (
        "interrupted"
    )
    limit = _event("task_complete", error={"message": "You've hit your usage limit."})
    assert codex_ending([_event("task_started"), limit]) == "usage_limit"
    assert codex_ending([_event("task_started"), _event("task_complete", error=None)]) == ""
    assert codex_ending([limit, _event("task_started"), _event("task_complete")]) == ""


def test_t3_run_status_decides():
    assert _ending("", "cancelled") == "stopped"
    assert _ending("", "interrupted") == "interrupted"
    assert _ending("usage_limit", "failed") == "usage_limit"
    assert _ending("", "failed") == "error"
    assert _ending("interrupted", "completed") == ""
    assert _ending("interrupted", "") == "interrupted"


def test_annotate_marks_agent_started_chats():
    snapshot = T3Snapshot(
        threads={
            "parent": T3Thread(id="parent", chats=["claude:a", "codex:z"], last_run="completed"),
            "child": T3Thread(id="child", chats=["codex:b"], last_run="cancelled"),
        },
        children={
            "child": T3Child(
                parent="parent",
                child="child",
                origin="app_owned",
                status="cancelled",
                provider="codex",
            )
        },
        by_chat={"claude:a": "parent", "codex:b": "child"},
    )
    rows = [
        SessionSummary(id="claude:a", source="claude"),
        SessionSummary(id="codex:b", source="codex"),
    ]
    parent, child = annotate(rows, snapshot)
    assert not parent.started_by_agent and parent.ending == ""
    assert parent.thread_chats == ["codex:z"] and child.thread_chats == []
    assert child.started_by_agent and child.ending == "stopped"
    # Index rows are shared: never mutated.
    assert rows[1].ending == "" and not rows[1].started_by_agent
