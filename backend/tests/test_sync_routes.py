"""The change-only feed over HTTP, the busy guard and the access log."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ccsweb import quiet
from ccsweb.api import routes
from ccsweb.api.app import create_app
from ccsweb.registry import Registry
from ccsweb.sync import SyncFeed


@pytest.fixture
def client(monkeypatch):
    registry = Registry()  # isolated from this machine's history
    monkeypatch.setattr(routes, "_registry", registry)
    feed = SyncFeed(registry.index, lambda: [])
    feed.rebuild_gap = 0.0
    monkeypatch.setattr(routes, "_feed", feed)
    return TestClient(create_app(), client=("127.0.0.1", 5000))


def test_the_feed_answers_with_a_cursor_and_nothing_when_idle(client):
    first = client.get("/api/sync/sessions")
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    body = first.json()
    assert body["reset"] and body["changed"] == []
    again = client.get("/api/sync/sessions", params={"since": body["cursor"]}).json()
    assert again == {"cursor": body["cursor"], "reset": False, "changed": [], "removed": []}


def test_waits_are_capped(client):
    assert client.get("/api/sync/sessions", params={"wait": 301}).status_code == 422


def _request(host):
    return SimpleNamespace(client=SimpleNamespace(host=host))


def test_other_machines_are_asked_to_come_back_while_this_one_is_busy(monkeypatch):
    monkeypatch.setattr(quiet, "busy", lambda: "full-screen app")
    routes._not_while_busy(_request("127.0.0.1"))  # this machine's own browser is never refused
    with pytest.raises(HTTPException) as refused:
        routes._not_while_busy(_request("100.64.0.9"))
    assert refused.value.status_code == 503
    assert refused.value.headers["Retry-After"] == "600"
    monkeypatch.setattr(quiet, "busy", lambda: None)
    routes._not_while_busy(_request("100.64.0.9"))


def test_requests_are_logged_with_status_size_and_time(client, caplog):
    with caplog.at_level(logging.INFO, logger="ccsweb.access"):
        client.get("/api/sync/sessions", params={"since": "x.1"})
    line = next(r.getMessage() for r in caplog.records if r.name == "ccsweb.access")
    assert "GET /api/sync/sessions?since=x.1" in line
    assert " 200 " in line and "ms" in line
