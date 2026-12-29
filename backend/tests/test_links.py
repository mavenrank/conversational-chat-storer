"""Families of agents from chat records and T3 Code's state."""

from __future__ import annotations

import json
import sqlite3

from ccsweb.links import family
from ccsweb.models import SessionSummary
from ccsweb.sources.t3state import T3Child, T3Snapshot, T3State, T3Thread


def row(id: str, **kw) -> SessionSummary:
    return SessionSummary(id=id, source=id.split(":")[0], title=id, **kw)


def test_native_and_t3_links_make_one_tree():
    rows = [
        row("claude:root"),
        row("claude:agent-1", is_subagent=True, parent_session_id="claude:root"),
        row("codex:child", models=["gpt-6-luna"]),
    ]
    snapshot = T3Snapshot(
        threads={
            "t-root": T3Thread(id="t-root", chats=["claude:root"]),
            "t-child": T3Thread(
                id="t-child", parent="t-root", relationship="subagent", chats=["codex:child"]
            ),
            "t-gone": T3Thread(id="t-gone", title="Lost task", parent="t-root"),
            "t-native": T3Thread(id="t-native", parent="t-root"),
        },
        children={
            "t-child": T3Child(
                "t-root", "t-child", "app_owned", "completed", "codex", "gpt-6-luna"
            ),
            "t-gone": T3Child(
                "t-root", "t-gone", "app_owned", "failed", "codex", title="Lost task"
            ),
            "t-native": T3Child("t-root", "t-native", "provider_native", "completed", "claude"),
        },
    )
    tree = family("codex:child", rows, snapshot)
    assert tree.root == "claude:root"
    by_id = {node.id: node for node in tree.nodes}
    assert by_id["claude:agent-1"].kind == "subagent"
    assert by_id["codex:child"].kind == "delegate"
    assert by_id["codex:child"].status == "completed"
    assert by_id["t3:t-gone"].title == "Lost task" and not by_id["t3:t-gone"].listed
    assert "t3:t-native" not in by_id  # already linked from the transcript


def test_t3_state_reads_only_a_known_schema(tmp_path):
    path = tmp_path / "statev2.sqlite"
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE effect_sql_migrations (migration_id INTEGER);
        INSERT INTO effect_sql_migrations VALUES (164);
        CREATE TABLE orchestration_v2_projection_threads
          (thread_id TEXT, project_id TEXT, title TEXT, created_at TEXT, payload_json TEXT);
        CREATE TABLE projection_projects (project_id TEXT, title TEXT);
        INSERT INTO projection_projects VALUES ('p1', 'fleet');
        CREATE TABLE orchestration_v2_projection_provider_threads
          (thread_id TEXT, provider TEXT, payload_json TEXT);
        CREATE TABLE orchestration_v2_projection_subagents
          (thread_id TEXT, child_thread_id TEXT, origin TEXT, status TEXT,
           provider TEXT, payload_json TEXT);
        """
    )
    lineage = {"lineage": {"parentThreadId": "a", "relationshipToParent": "subagent"}}
    db.execute(
        "INSERT INTO orchestration_v2_projection_threads VALUES ('b', 'p1', 'Child', '2026', ?)",
        (json.dumps(lineage),),
    )
    db.execute(
        "INSERT INTO orchestration_v2_projection_provider_threads VALUES ('b', 'codex', ?)",
        (json.dumps({"nativeThreadRef": {"nativeId": "n1"}}),),
    )
    db.commit()
    db.close()
    snapshot = T3State(path, min_interval=0).snapshot()
    assert snapshot.by_chat == {"codex:n1": "b"}
    assert snapshot.threads["b"].parent == "a"
    assert snapshot.threads["b"].project == "fleet"

    old = tmp_path / "old.sqlite"
    db = sqlite3.connect(old)
    db.executescript(
        "CREATE TABLE effect_sql_migrations (migration_id INTEGER);"
        "INSERT INTO effect_sql_migrations VALUES (3);"
    )
    db.close()
    assert T3State(old, min_interval=0).snapshot().threads == {}


def test_activity_comes_from_t3_state_and_run_status():
    from ccsweb.activity import annotate

    rows = [
        row("claude:asking"),
        row("claude:delegating"),
        row("claude:bg"),
        row("claude:done"),
        row("codex:plain", run_status="running"),
        SessionSummary(id="@mbp/claude:x", source="claude", run_status="idle", device="mbp"),
    ]
    snapshot = T3Snapshot(
        threads={
            "a": T3Thread(id="a", pending_requests=1),
            "d": T3Thread(id="d"),
            "b": T3Thread(id="b", background=["bun build"]),
            "s": T3Thread(id="s", settled=True),
            "kid": T3Thread(id="kid", parent="d"),
        },
        children={"kid": T3Child("d", "kid", "app_owned", "running", "codex")},
        by_chat={
            "claude:asking": "a",
            "claude:delegating": "d",
            "claude:bg": "b",
            "claude:done": "s",
        },
    )
    states = {r.id: r.activity and r.activity.state for r in annotate(rows, snapshot)}
    assert states == {
        "claude:asking": "waiting_on_you",
        "claude:delegating": "delegated",
        "claude:bg": "waiting_background",
        "claude:done": "settled",
        "codex:plain": "working",
        "@mbp/claude:x": None,
    }
    assert rows[0].activity is None  # index rows are not changed


def test_runs_sum_up_each_family():
    from datetime import UTC, datetime

    from ccsweb.links import runs

    day = datetime(2026, 12, 23, 10, tzinfo=UTC)
    rows = [
        row("claude:root", created_at=day, updated_at=day, models=["claude-opus-5-5"]),
        row(
            "claude:agent-1",
            is_subagent=True,
            parent_session_id="claude:root",
            created_at=day,
            updated_at=datetime(2026, 12, 23, 11, tzinfo=UTC),
            models=["claude-haiku-5-5"],
        ),
        row("claude:alone", created_at=day, updated_at=day),
        row("claude:old", created_at=datetime(2026, 1, 1, tzinfo=UTC)),
        row(
            "claude:old-agent",
            is_subagent=True,
            parent_session_id="claude:old",
            updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
    ]
    found = runs(rows, T3Snapshot(threads={}, children={}), since="2026-12-01T00:00:00+00:00")
    assert [r.root.id for r in found] == ["claude:root"]
    run = found[0]
    assert run.agents == 1 and run.by_kind == {"subagent": 1}
    assert run.models == {"claude-opus-5-5": 1, "claude-haiku-5-5": 1}
    assert run.ended_at.startswith("2026-12-23T11")


def test_background_readers_reread_t3_state_only_for_new_chats_or_after_a_while(monkeypatch):
    from ccsweb.sources import t3state as module
    from ccsweb.sources.t3state import T3Snapshot, T3State

    clock = {"now": 1000.0}
    monkeypatch.setattr(module, "monotonic", lambda: clock["now"])
    state = T3State(min_interval=0)
    reads = []

    def read():
        reads.append(clock["now"])
        return T3Snapshot(by_chat={"claude:known": "t1"})

    monkeypatch.setattr(state, "_read", read)
    monkeypatch.setattr(state, "_file_stamp", lambda: (clock["now"],))  # T3 Code always writing

    state.snapshot_for(["claude:known", "claude:other"])
    assert len(reads) == 1
    clock["now"] += 10  # "other" is new: keep looking for its thread for a while
    state.snapshot_for(["claude:known", "claude:other"])
    assert len(reads) == 2
    clock["now"] += state.new_chat_seconds
    state.snapshot_for(["claude:known", "claude:other"])  # known, or looked for long enough
    assert len(reads) == 2
    state.snapshot_for(["claude:brand-new"])
    assert len(reads) == 3
    clock["now"] += state.new_chat_seconds + 1
    state.snapshot_for(["claude:known"])
    assert len(reads) == 3
    clock["now"] += state.background_seconds  # lineage changes still land, slowly
    state.snapshot_for(["claude:known"])
    assert len(reads) == 4
    clock["now"] += 1
    state.snapshot()  # page views read fresh state
    assert len(reads) == 5
