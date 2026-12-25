"""Search over backups: turns, parts, substrings, re-indexing on change."""

from __future__ import annotations

from datetime import UTC, datetime

from ccsweb.fts import HIT_END, HIT_START, SearchIndex, documents, fts_query
from ccsweb.models import Message, SessionDetail
from ccsweb.models.blocks import CommandDetail, TextBlock, ToolUseBlock

T = datetime(2026, 12, 23, tzinfo=UTC)


def chat(id: str, *turns: tuple[str, str, str | None]) -> SessionDetail:
    messages = []
    for i, (prompt, answer, command) in enumerate(turns):
        messages.append(
            Message(id=f"u{i}", role="user", blocks=[TextBlock(text=prompt)], started_at=T)
        )
        if command:
            messages.append(
                Message(
                    id=f"t{i}",
                    role="assistant",
                    blocks=[ToolUseBlock(name="Bash", detail=CommandDetail(command=command))],
                    started_at=T,
                )
            )
        messages.append(
            Message(id=f"a{i}", role="assistant", blocks=[TextBlock(text=answer)], started_at=T)
        )
    return SessionDetail(id=id, source="claude", title=id, messages=messages)


def test_documents_split_each_turn_into_parts():
    rows = documents(
        chat("claude:x", ("Fix the slider", "Done: it snaps to 5s", "bun test --filter slider"))
    )
    assert rows == [
        (0, "prompt", "Fix the slider"),
        (0, "answer", "Done: it snaps to 5s"),
        (0, "work", "Bash bun test --filter slider"),
    ]


def test_substring_search_finds_turns_and_marks_matches(tmp_path):
    index = SearchIndex(tmp_path / "s.sqlite")
    a = chat(
        "claude:a", ("hello", "world", None), ("Where is ccs-web/index.py?", "Here it is", None)
    )
    b = chat("claude:b", ("unrelated", "nothing", "uv run pytest"))
    index.sync({"claude:a": "h1", "claude:b": "h1"}, {"claude:a": a, "claude:b": b}.get, pause=0)
    hits = index.search("CCS-WEB/index")
    assert [(h.chat, h.turn, h.part) for h in hits] == [("claude:a", 1, "prompt")]
    assert HIT_START in hits[0].snippet and HIT_END in hits[0].snippet
    assert [h.chat for h in index.search("pytest")] == ["claude:b"]
    assert index.search("pytest", chat="claude:a") == []
    assert index.search("ab") == []  # trigrams need three characters
    assert index.ready and index.progress == (2, 2)


def test_changed_backups_are_reindexed_and_removed_ones_dropped(tmp_path):
    index = SearchIndex(tmp_path / "s.sqlite")
    old = chat("claude:a", ("first draft", "ok", None))
    new = chat("claude:a", ("second draft", "ok", None))
    index.sync({"claude:a": "h1"}, {"claude:a": old}.get, pause=0)
    assert index.sync({"claude:a": "h1"}, {"claude:a": old}.get, pause=0) == 0
    index.sync({"claude:a": "h2"}, {"claude:a": new}.get, pause=0)
    assert index.search("first") == [] and len(index.search("second")) == 1
    index.sync({}, {}.get, pause=0)
    assert index.search("second") == []


def test_query_punctuation_is_literal(tmp_path):
    assert fts_query('say "hi" OR NOT') == '"say ""hi"" OR NOT"'
    index = SearchIndex(tmp_path / "s.sqlite")
    index.sync(
        {"c:1": "h"}, {"c:1": chat("c:1", ('he said "AND" NOT * quietly', "x", None))}.get, pause=0
    )
    assert len(index.search('"AND" NOT *')) == 1


def test_search_route_groups_orders_and_hides_reviews(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from ccsweb.api import routes
    from ccsweb.api.app import create_app
    from ccsweb.models import SessionSummary

    index = SearchIndex(tmp_path / "s.sqlite")
    old = chat("claude:old", ("deploy the slider", "ok", None))
    new = chat("claude:new", ("slider again", "the slider works", None))
    review = chat("codex:review", ("review: slider change", "approve", None))
    for c in (old, new, review):
        index.put(c.id, "h", documents(c))
    rows = [
        SessionSummary(id="claude:old", source="claude", title="Old", updated_at=T),
        SessionSummary(
            id="claude:new", source="claude", title="Slider work", updated_at=T.replace(day=24)
        ),
        SessionSummary(id="codex:review", source="codex", title="Review", is_approval_review=True),
        SessionSummary(id="claude:t", source="claude", title="Slider notes", updated_at=T),
    ]
    monkeypatch.setattr(routes, "_search", index)
    monkeypatch.setattr(routes._registry, "list_sessions", lambda **_: rows)
    monkeypatch.setattr(routes._archive, "summaries", lambda: {})
    client = TestClient(create_app(), client=("127.0.0.1", 50000))

    body = client.get("/api/search?q=slider").json()
    ids = [r["session"]["id"] for r in body["results"]]
    # Title and text, then text, then the title alone; no reviews.
    assert ids == ["claude:new", "claude:old", "claude:t"]
    assert [h["turn"] for h in body["results"][0]["hits"]] == [0, 0]
    assert "codex:review" in [
        r["session"]["id"]
        for r in client.get("/api/search?q=slider&include_reviews=true").json()["results"]
    ]
    found = client.get("/api/search?q=slider&chat=claude:new").json()["results"]
    assert [r["session"]["id"] for r in found] == ["claude:new"]


def test_search_status_reports_size(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from ccsweb.api import routes
    from ccsweb.api.app import create_app

    index = SearchIndex(tmp_path / "s.sqlite")
    index.put("claude:a", "h", [(0, "prompt", "hello there")])
    monkeypatch.setattr(routes, "_search", index)
    body = TestClient(create_app(), client=("127.0.0.1", 50000)).get("/api/search/status").json()
    assert body["size_bytes"] > 0
    assert body["ready"] is False
