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
