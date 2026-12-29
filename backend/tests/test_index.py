"""The persisted session index and the API built on it."""

from __future__ import annotations

from datetime import UTC, datetime

from ccsweb.index import SessionIndex
from ccsweb.models import SessionSummary


def summary(sid: str, title: str = "t") -> SessionSummary:
    return SessionSummary(
        id=sid, source="codex", title=title, updated_at=datetime(2026, 12, 1, tzinfo=UTC)
    )


def test_replace_reports_only_real_changes_and_tracks_them_by_version(tmp_path):
    index = SessionIndex(tmp_path / "index.sqlite")
    assert index.replace(("", "codex"), [summary("codex:a"), summary("codex:b")]) == [
        "codex:a",
        "codex:b",
    ]
    first = index.version
    assert index.replace(("", "codex"), [summary("codex:a"), summary("codex:b")]) == []
    assert index.version == first
    assert index.replace(("", "codex"), [summary("codex:a", "renamed")]) == ["codex:a", "codex:b"]
    assert index.changes_since(first) == ["codex:a", "codex:b"]
    assert index.changes_since(index.version) == []
    assert [s.title for s in index.sessions()] == ["renamed"]


def test_scopes_are_independent_and_survive_a_restart(tmp_path):
    path = tmp_path / "index.sqlite"
    index = SessionIndex(path)
    index.replace(("", "codex"), [summary("codex:a")])
    index.replace(("mba", "*"), [summary("@mba/codex:a")])
    index.replace(("", "codex"), [])
    assert [s.id for s in index.sessions()] == ["@mba/codex:a"]

    again = SessionIndex(path)
    assert [s.id for s in again.sessions()] == ["@mba/codex:a"]
    assert again.is_known(("", "codex")) is False  # no rows left to remember it by
    assert again.is_known(("mba", "*"))


def test_old_versions_ask_for_a_full_refetch(tmp_path):
    index = SessionIndex(None)
    for i in range(80):
        index.replace(("", "codex"), [summary("codex:a", str(i))])
    assert index.changes_since(0) is None


def test_listing_is_served_from_the_index_with_etags(monkeypatch):
    from fastapi.testclient import TestClient

    from ccsweb.api import routes
    from ccsweb.api.app import create_app
    from ccsweb.registry import Registry

    # Isolated from this machine's history and from background pricing.
    monkeypatch.setattr(routes, "_registry", Registry())
    client = TestClient(create_app(), client=("127.0.0.1", 5000))
    first = client.get("/api/sessions", params={"limit": 5})
    assert first.status_code == 200
    etag = first.headers["etag"]
    again = client.get("/api/sessions", params={"limit": 5}, headers={"If-None-Match": etag})
    assert again.status_code == 304
    routes._registry.index.touch()
    changed = client.get("/api/sessions", params={"limit": 5}, headers={"If-None-Match": etag})
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag


def test_a_slow_source_is_rescanned_less_often():
    import time as clock

    from ccsweb.index import Indexer

    class SlowRegistry:
        adapters = {"codex": None}
        peers: list = []

        def refresh_source(self, source_id):
            clock.sleep(0.05)
            return []

    indexer = Indexer(SessionIndex(None), SlowRegistry())
    assert indexer._gap("codex") == indexer.min_interval
    indexer.refresh("codex")
    indexer.min_interval = 0.0
    assert indexer._gap("codex") >= 0.05 * indexer.cost_factor
