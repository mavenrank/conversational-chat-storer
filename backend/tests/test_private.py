"""Fleet chats are left out of CCS: not indexed, listed, served, backed up or searched."""

from __future__ import annotations

import json

from ccsweb.index import SessionIndex
from ccsweb.models import SessionSummary
from ccsweb.private import Privacy
from ccsweb.registry import Registry
from ccsweb.sources.t3state import T3Snapshot, T3Thread


def row(id: str, **kw) -> SessionSummary:
    return SessionSummary(id=id, source=id.split(":")[0], title=id, **kw)


def test_fleet_folders_on_any_machine_are_private():
    privacy = Privacy(None)
    rows = [
        row("claude:win", cwd="C:\\Users\\Ananth\\Documents\\fleet"),
        row("claude:mac", cwd="/Users/ananth/Documents/fleet-tools/src"),
        row("claude:other", cwd="/Users/ananth/Documents/fleetwood-notes-elsewhere/x"),
        row("claude:fine", cwd="/Users/ananth/Repos/ccs"),
        row("claude:sub", is_subagent=True, parent_session_id="claude:win"),
        row("claude:subsub", is_subagent=True, parent_session_id="claude:sub"),
    ]
    hidden = privacy.private_ids(rows)
    # Anything named fleet* under Documents counts, as the fleet rules say.
    assert hidden == {"claude:win", "claude:mac", "claude:other", "claude:sub", "claude:subsub"}


def test_t3_projects_and_pinned_threads_are_private(tmp_path):
    path = tmp_path / "private.json"
    path.write_text(json.dumps({"t3_threads": ["mcp:pinned"]}))
    privacy = Privacy(path)
    snapshot = T3Snapshot(
        threads={
            "t-fleet": T3Thread(id="t-fleet", project="Fleet"),
            "t-child": T3Thread(id="t-child", parent="t-fleet"),
            "mcp:pinned": T3Thread(id="mcp:pinned", project="ops"),
            "t-work": T3Thread(id="t-work", project="ccs"),
        },
        by_chat={
            "codex:a": "t-fleet",
            "codex:b": "t-child",
            "claude:c": "mcp:pinned",
            "claude:d": "t-work",
        },
    )
    rows = [row("codex:a"), row("codex:b"), row("claude:c"), row("claude:d")]
    assert privacy.private_ids(rows, snapshot) == {"codex:a", "codex:b", "claude:c"}
    # Another machine's chat is judged by its folder only; its T3 is not ours.
    assert not privacy.private_ids([row("codex:a", device="io")], snapshot)


def test_registry_never_indexes_lists_or_serves_private_chats(tmp_path):
    privacy = Privacy(None)
    registry = Registry(index=SessionIndex(None))
    registry.private = lambda rows: privacy.private_ids(rows)
    rows = [
        row("claude:fleet", cwd="/Users/a/Documents/fleet"),
        row("claude:work", cwd="/Users/a/Repos/x"),
    ]
    registry.index.replace(("", "claude"), registry.public(rows))
    assert registry.index.get("claude:fleet") is None
    assert [s.id for s in registry.list_sessions()] == ["claude:work"]
    assert registry.is_private("claude:fleet")
    assert registry.get_session("claude:fleet") is None
    assert not registry.is_private("claude:work")


def test_search_neither_indexes_nor_drops_held_chats(tmp_path):
    from ccsweb.fts import SearchIndex

    index = SearchIndex(tmp_path / "search.sqlite")
    index.put("claude:old-fleet", "h1", [(0, "prompt", "kept until purged")])
    loads = []
    index.sync(
        {"claude:old-fleet": "h2"}, lambda chat: loads.append(chat), held={"claude:old-fleet"}
    )
    assert loads == []
    assert "claude:old-fleet" in index.indexed()


def test_fleet_ids_file_hides_chats_on_any_machine(tmp_path):
    ids = tmp_path / "private-threads.txt"
    privacy = Privacy(None, fleet_ids=ids)
    rows = [
        row("codex:019a-sess"),
        SessionSummary(
            id="@notebook14/claude:5e1f-remote", source="claude", title="r", device="notebook14"
        ),
        row("claude:t3-chat"),
        row("claude:sub", is_subagent=True, parent_session_id="@notebook14/claude:5e1f-remote"),
        row("claude:fine"),
    ]
    snapshot = T3Snapshot(
        threads={"mcp:thread-x": T3Thread(id="mcp:thread-x", project="ops")},
        by_chat={"claude:t3-chat": "mcp:thread-x"},
    )
    # Missing file: nothing extra is hidden, nothing breaks.
    assert privacy.private_ids(rows, snapshot) == set()

    ids.write_text("019a-sess\n\n  claude:5e1f-remote \nmcp:thread-x\n")
    assert privacy.private_ids(rows, snapshot) == {
        "codex:019a-sess",
        "@notebook14/claude:5e1f-remote",
        "claude:t3-chat",
        "claude:sub",
    }

    # Rewritten by the fleet tool: picked up again; removed: back to nothing.
    ids.write_text("019a-sess\n")
    assert privacy.private_ids(rows, snapshot) == {"codex:019a-sess"}
    ids.unlink()
    assert privacy.private_ids(rows, snapshot) == set()


def _t3_db(path):
    """A T3 Code state database with one thread 'b' (chat codex:n1) in project 'ccs'."""
    import sqlite3

    db = sqlite3.connect(path)
    db.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE effect_sql_migrations (migration_id INTEGER);
        INSERT INTO effect_sql_migrations VALUES (164);
        CREATE TABLE orchestration_v2_projection_threads
          (thread_id TEXT, project_id TEXT, title TEXT, created_at TEXT, payload_json TEXT);
        CREATE TABLE projection_projects (project_id TEXT, title TEXT, updated_at TEXT);
        INSERT INTO projection_projects VALUES ('p-ccs', 'ccs', '2026-12-01');
        INSERT INTO projection_projects VALUES ('p-fleet', 'fleet', '2026-12-01');
        INSERT INTO orchestration_v2_projection_threads VALUES ('b', 'p-ccs', 'Work', '2026', '{}');
        CREATE TABLE orchestration_v2_projection_provider_threads
          (thread_id TEXT, provider TEXT, payload_json TEXT);
        INSERT INTO orchestration_v2_projection_provider_threads
          VALUES ('b', 'codex', '{"nativeThreadRef": {"nativeId": "n1"}}');
        CREATE TABLE orchestration_v2_projection_subagents
          (thread_id TEXT, child_thread_id TEXT, origin TEXT, status TEXT,
           provider TEXT, payload_json TEXT);
        """
    )
    db.commit()
    return db


def test_a_chat_whose_thread_moves_into_a_fleet_project_leaves_every_answer_within_seconds(
    tmp_path, monkeypatch
):
    """T3 Code moves an already-listed chat's thread into a fleet project.

    Without a full re-read of T3 Code's state (the indexer does one only every
    10 minutes), the chat and its subagent stop being listed, synced and served
    within the watch interval (5 s).
    """
    import time
    from collections import OrderedDict

    from fastapi.testclient import TestClient

    from ccsweb.api import routes
    from ccsweb.api.app import create_app
    from ccsweb.private import PrivacyWatch
    from ccsweb.sources.t3state import T3State
    from ccsweb.sync import SyncFeed

    db = _t3_db(tmp_path / "statev2.sqlite")
    t3 = T3State(tmp_path / "statev2.sqlite", min_interval=1e9)  # no full re-reads at all
    assert t3.snapshot().threads["b"].project == "ccs"
    full_reads = []
    read = t3._read
    monkeypatch.setattr(t3, "_read", lambda: full_reads.append(1) or read())

    privacy = Privacy(None)
    registry = Registry(index=SessionIndex(None))
    registry.private = lambda rows: privacy.private_ids(
        rows, t3.snapshot_for([r.id for r in rows if not r.device])
    )
    t3.on_change = registry.index.touch
    chats = [
        row("codex:n1", cwd="/Users/a/Repos/ccs"),
        row("codex:n1-sub", is_subagent=True, parent_session_id="codex:n1"),
        row("codex:other", cwd="/Users/a/Repos/ccs"),
    ]
    registry.index.replace(("", "codex"), registry.public(chats))
    feed = SyncFeed(
        registry.index,
        lambda: registry.list_sessions(
            include_subagents=True, include_forks=True, include_peers=False
        ),
    )
    feed.rebuild_gap = 0.0
    monkeypatch.setattr(routes, "_registry", registry)
    monkeypatch.setattr(routes, "_feed", feed)
    monkeypatch.setattr(routes, "_t3", t3)
    monkeypatch.setattr(routes, "_responses", OrderedDict())
    client = TestClient(create_app(), client=("127.0.0.1", 5000))

    first = client.get("/api/sync/sessions").json()
    assert {c["id"] for c in first["changed"]} == {"codex:n1", "codex:n1-sub", "codex:other"}
    listed = client.get("/api/sessions", params={"include_subagents": True}).json()
    assert {c["id"] for c in listed} == {"codex:n1", "codex:n1-sub", "codex:other"}

    watch = PrivacyWatch(privacy, t3, registry.index.touch, interval=0.05)
    watch.start()
    try:
        assert watch.interval <= 5 and t3.privacy_seconds <= 5
        db.execute("UPDATE orchestration_v2_projection_threads SET project_id = 'p-fleet'")
        db.commit()
        started = time.monotonic()
        answer = client.get(
            "/api/sync/sessions", params={"since": first["cursor"], "wait": 5}
        ).json()
        took = time.monotonic() - started
    finally:
        watch.stop()
        t3.close()
        db.close()

    assert answer["removed"] == ["codex:n1", "codex:n1-sub"] and answer["changed"] == []
    assert took < 5
    listed = client.get("/api/sessions", params={"include_subagents": True}).json()
    assert [c["id"] for c in listed] == ["codex:other"]
    assert registry.is_private("codex:n1") and registry.is_private("codex:n1-sub")
    assert registry.get_session("codex:n1") is None
    assert not full_reads  # only the cheap check ran


def test_the_watch_announces_rule_file_changes(tmp_path):
    from ccsweb.private import PrivacyWatch

    rules = tmp_path / "private.json"
    rules.write_text(json.dumps({"t3_threads": []}))
    touches = []
    watch = PrivacyWatch(Privacy(rules), None, lambda: touches.append(1))
    assert not watch.check() and not watch.check()
    rules.write_text(json.dumps({"t3_threads": ["mcp:newly-pinned"]}))
    assert watch.check() and touches == [1]
    assert not watch.check()
