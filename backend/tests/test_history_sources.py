"""Codex SQLite-only history and Claude Code subagent transcripts."""

import json
import sqlite3
from contextlib import closing

from ccsweb.sources.claude import ClaudeAdapter
from ccsweb.sources.codex import CodexAdapter


def _codex_root(tmp_path):
    root = tmp_path / ".codex"
    (root / "sessions").mkdir(parents=True)
    with closing(sqlite3.connect(root / "state_5.sqlite")) as db:
        db.execute(
            "CREATE TABLE threads (id TEXT, rollout_path TEXT, created_at INT, updated_at INT,"
            " source TEXT, thread_source TEXT, cwd TEXT, title TEXT, model TEXT, archived INT)"
        )
        db.execute("CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT)")
        db.execute(
            "INSERT INTO threads VALUES ('t1', 'C:/gone/rollout-t1.jsonl', 1, 2, 'vscode', NULL,"
            " 'C:/Repos/app', 'Find project gaps', 'gpt-6.1-sol', 0)"
        )
        db.execute(
            "INSERT INTO threads VALUES ('t2', 'C:/gone/rollout-t2.jsonl', 1, 2,"
            ' \'{"subagent": {"thread_spawn": {"parent_thread_id": "t1"}}}\', \'subagent\','
            " 'C:/Repos/app', 'worker', 'gpt-6-luna', 0)"
        )
        db.execute("INSERT INTO thread_spawn_edges VALUES ('t1', 't2')")
        db.commit()
    items = [
        (
            "t1",
            "u1",
            "userMessage",
            {
                "type": "userMessage",
                "id": "u1",
                "content": [{"type": "text", "text": "find the gaps"}, {"type": "localImage"}],
            },
        ),
        (
            "t1",
            "u1",
            "reasoning",
            {"type": "reasoning", "summary": ["**Planning**", "look"], "content": []},
        ),
        (
            "t1",
            "u1",
            "commandExecution",
            {
                "type": "commandExecution",
                "id": "c1",
                "command": '"C:\\\\pwsh.exe" -Command "rg --files"',
                "commandActions": [],
                "aggregatedOutput": "a.py",
                "exitCode": 0,
                "status": "completed",
            },
        ),
        (
            "t1",
            "u1",
            "fileChange",
            {
                "type": "fileChange",
                "id": "f1",
                "status": "completed",
                "changes": [{"path": "a.py", "diff": "@@ -1 +1 @@\n-a\n+b\n"}],
            },
        ),
        (
            "t1",
            "u1",
            "collabAgentToolCall",
            {
                "type": "collabAgentToolCall",
                "id": "s1",
                "tool": "spawnAgent",
                "status": "completed",
                "receiverThreadIds": ["t2"],
                "prompt": "Inspect tests",
            },
        ),
        ("t1", "u1", "agentMessage", {"type": "agentMessage", "text": "Found two gaps."}),
        ("t1", "u2", "contextCompaction", {"type": "contextCompaction", "id": "k"}),
        (
            "t2",
            "w1",
            "userMessage",
            {"type": "userMessage", "content": [{"type": "text", "text": "Inspect tests"}]},
        ),
    ]
    with closing(sqlite3.connect(root / "thread_history_1.sqlite")) as db:
        db.execute(
            "CREATE TABLE thread_items (thread_id TEXT, turn_id TEXT, item_id TEXT,"
            " rollout_ordinal INT, created_at_ms INT, item_json TEXT, item_type TEXT,"
            " updated_at_ordinal INT, started_at_ms INT, completed_at_ms INT)"
        )
        db.execute(
            "CREATE TABLE thread_turns (thread_id TEXT, turn_id TEXT, rollout_ordinal INT,"
            " status TEXT)"
        )
        for ordinal, (thread, turn, kind, item) in enumerate(items):
            db.execute(
                "INSERT INTO thread_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    thread,
                    turn,
                    str(ordinal),
                    ordinal,
                    1_790_000_000_000 + ordinal,
                    json.dumps(item),
                    kind,
                    ordinal,
                    None,
                    None,
                ),
            )
        db.execute("INSERT INTO thread_turns VALUES ('t1', 'u1', 0, 'completed')")
        db.commit()
    return root


def test_codex_threads_whose_rollouts_were_migrated_are_read_from_sqlite(tmp_path):
    adapter = CodexAdapter(_codex_root(tmp_path))
    sessions = {s.id: s for s in adapter.list_sessions()}
    assert set(sessions) == {"t1", "t2"}
    chat, child = sessions["t1"], sessions["t2"]
    assert chat.title == "Find project gaps" and not chat.is_subagent
    assert chat.run_status == "idle" and chat.subagent_count == 1
    assert child.is_subagent and child.parent_session_id == "t1"

    detail = adapter.get_session("t1")
    roles = [m.role for m in detail.messages]
    assert roles == ["user", "assistant", "info"]
    assert "[1 attached image]" in detail.messages[0].text
    blocks = detail.messages[1].blocks
    assert [b.kind for b in blocks] == ["thinking", "tool_use", "tool_use", "tool_use", "text"]
    assert blocks[0].subject == "Planning"
    assert blocks[1].detail.command == "rg --files"
    assert "+b" in blocks[2].detail.unified_diff
    assert blocks[3].detail.child_session_id == "t2"
    assert [s.id for s in detail.subagents] == ["t2"]


def _claude_root(tmp_path):
    project = tmp_path / ".claude" / "projects" / "C--Repos-app"
    runs = project / "p1" / "subagents"
    runs.mkdir(parents=True)

    def write(path, records):
        path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

    write(
        project / "p1.jsonl",
        [
            {
                "type": "user",
                "uuid": "a",
                "timestamp": "2026-12-01T00:00:00Z",
                "cwd": "C:/Repos/app",
                "message": {"role": "user", "content": "Transcribe the slides"},
            },
            {
                "type": "assistant",
                "uuid": "b",
                "timestamp": "2026-12-01T00:00:01Z",
                "message": {
                    "model": "claude-opus-5-5",
                    "stop_reason": "end_turn",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "Agent",
                            "input": {"description": "Batch 1", "prompt": "Do it"},
                        }
                    ],
                },
            },
        ],
    )
    write(
        runs / "agent-x1.jsonl",
        [
            {
                "type": "user",
                "uuid": "c",
                "isSidechain": True,
                "timestamp": "2026-12-01T00:00:02Z",
                "message": {"role": "user", "content": "Do it"},
            },
            {
                "type": "assistant",
                "uuid": "d",
                "isSidechain": True,
                "timestamp": "2026-12-01T00:00:03Z",
                "message": {
                    "model": "claude-haiku-5-5",
                    "stop_reason": "end_turn",
                    "content": [{"type": "text", "text": "Done"}],
                },
            },
        ],
    )
    (runs / "agent-x1.meta.json").write_text(
        json.dumps({"description": "Batch 1", "toolUseId": "toolu_1", "finished": True})
    )
    return tmp_path / ".claude"


def test_claude_subagent_transcripts_attach_to_their_parent_and_tool_call(tmp_path):
    adapter = ClaudeAdapter(_claude_root(tmp_path))
    sessions = {s.id: s for s in adapter.list_sessions()}
    assert set(sessions) == {"p1", "agent-x1"}
    assert sessions["p1"].subagent_count == 1 and sessions["p1"].run_status == "idle"
    child = sessions["agent-x1"]
    assert child.is_subagent and child.parent_session_id == "p1" and child.title == "Batch 1"

    parent = adapter.get_session("p1")
    call = parent.messages[1].blocks[0]
    assert call.detail.child_session_id == "agent-x1"
    assert [s.id for s in parent.subagents] == ["agent-x1"]
    opened = adapter.get_session("agent-x1")
    assert opened.title == "Batch 1" and opened.messages[-1].text == "Done"


def test_claude_listing_reuses_scans_of_unchanged_transcripts(tmp_path, monkeypatch):
    import ccsweb.sources.claude as claude

    adapter = ClaudeAdapter(_claude_root(tmp_path))
    adapter.list_sessions()
    calls = []
    original = claude._scan
    monkeypatch.setattr(claude, "_scan", lambda *a, **k: calls.append(a) or original(*a, **k))
    adapter.list_sessions()
    assert calls == []


def test_history_only_codex_threads_take_their_folder_from_the_first_command(tmp_path):
    root = _codex_root(tmp_path)
    rows = [
        (0, "userMessage", {"type": "userMessage", "content": [{"type": "text", "text": "hi"}]}),
        (1, "commandExecution", {"type": "commandExecution", "cwd": "\\\\?\\C:\\Repos\\lost"}),
        (2, "commandExecution", {"type": "commandExecution", "cwd": "C:\\elsewhere"}),
    ]
    with closing(sqlite3.connect(root / "thread_history_1.sqlite")) as db:
        for ordinal, kind, item in rows:
            db.execute(
                "INSERT INTO thread_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("t9", "x", str(ordinal), ordinal, 1, json.dumps(item), kind, 0, None, None),
            )
        db.commit()
    sessions = {s.id: s for s in CodexAdapter(root).list_sessions()}
    assert sessions["t9"].cwd == "C:\\Repos\\lost"
    assert sessions["t9"].project.name == "lost"
    assert sessions["t1"].cwd == "C:/Repos/app"  # the metadata row still wins
