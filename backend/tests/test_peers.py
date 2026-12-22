"""Indexing another machine's history over HTTP, and refusing unauthenticated readers."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from ccsweb.index import Indexer
from ccsweb.peers import Peer
from ccsweb.registry import Registry


def indexed(*peers: Peer) -> Registry:
    """A registry whose index has polled each peer once."""
    registry = Registry(peers=list(peers))
    indexer = Indexer(registry.index, registry)
    for peer in peers:
        indexer.refresh_peer(peer)
    return registry


TOKEN = "s3cret"

SUMMARY = {
    "id": "codex:thread-1",
    "source": "codex",
    "title": "Remote chat",
    "updated_at": "2026-12-20T10:00:00Z",
    "subagent_count": 1,
    "cost_estimate": {"estimated_usd": 1.5, "complete": True, "rates_verified_at": "x"},
}
CHILD = {**SUMMARY, "id": "codex:child", "is_subagent": True, "parent_session_id": "codex:thread-1"}
DETAIL = {
    **SUMMARY,
    "messages": [
        {
            "id": "m1",
            "role": "assistant",
            "blocks": [
                {
                    "kind": "tool_use",
                    "tool_id": "t1",
                    "name": "spawn",
                    "detail": {"category": "subagent", "child_session_id": "codex:child"},
                }
            ],
        }
    ],
    "subagents": [CHILD],
}


@pytest.fixture
def peer_url():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            seen.append(self.path)
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self.send_response(401)
                self.end_headers()
                return
            if self.path.startswith("/api/sessions?"):
                body = [SUMMARY, CHILD]
            elif self.path.startswith("/api/sessions/codex%3Athread-1?"):
                body = DETAIL
            else:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()


def test_peer_sessions_merge_with_device_ids_and_open_by_those_ids(peer_url):
    url, seen = peer_url
    registry = indexed(Peer("mba", url, TOKEN))

    listed = registry.list_sessions()
    assert [s.id for s in listed] == ["@mba/codex:thread-1"]
    assert listed[0].device == "mba"
    assert listed[0].cost_estimate.estimated_usd == 1.5
    # The peer is asked for its own history only, never for its peers.
    assert "local_only=true" in seen[0]

    detail = registry.get_session("@mba/codex:thread-1")
    assert detail.title == "Remote chat"
    assert detail.messages[0].blocks[0].detail.child_session_id == "@mba/codex:child"
    assert detail.subagents[0].parent_session_id == "@mba/codex:thread-1"


def test_offline_or_wrong_token_peer_keeps_the_list_working(peer_url):
    url, _ = peer_url
    wrong = Peer("mba", url, "nope")
    assert indexed(wrong).list_sessions() == []
    assert wrong.status().error == "Wrong token"
    gone = Peer("gone", "http://127.0.0.1:9", TOKEN, timeout_seconds=1)
    assert indexed(gone).list_sessions() == []
    assert not gone.status().online


def test_a_sleeping_machine_keeps_its_chats_listed(peer_url):
    url, _ = peer_url
    peer = Peer("mba", url, TOKEN)
    registry = indexed(peer)
    version = registry.index.version
    peer.url = "http://127.0.0.1:9"
    peer.timeout_seconds = 1
    Indexer(registry.index, registry).refresh_peer(peer)
    assert [s.id for s in registry.list_sessions()] == ["@mba/codex:thread-1"]
    assert not peer.status().online
    # Going offline is announced once, so the device list can update.
    assert registry.index.version == version + 1


def test_network_clients_need_the_token(monkeypatch):
    from ccsweb.api.app import create_app

    monkeypatch.setenv("CCSWEB_TOKEN", TOKEN)
    app = create_app()
    remote = TestClient(app, client=("100.64.0.2", 5000))
    assert remote.get("/health").status_code == 401
    assert remote.get("/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    ok = remote.get("/health", headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200
    local = TestClient(app, client=("127.0.0.1", 5000))
    assert local.get("/health").status_code == 200


def test_allowed_tailnet_device_needs_no_token(monkeypatch):
    from ccsweb.api.app import create_app

    monkeypatch.delenv("CCSWEB_TOKEN", raising=False)
    monkeypatch.setenv("CCSWEB_ALLOW_FROM", "100.104.186.2")
    app = create_app()
    assert TestClient(app, client=("100.104.186.2", 5000)).get("/health").status_code == 200
    assert TestClient(app, client=("100.69.94.80", 5000)).get("/health").status_code == 401


def test_other_machines_cannot_write(monkeypatch):
    from ccsweb.api.app import create_app

    monkeypatch.setenv("CCSWEB_ALLOW_FROM", "100.104.186.2")
    client = TestClient(create_app(), client=("100.104.186.2", 5000))
    assert client.post("/api/costs/refresh").status_code == 405
    assert client.post("/api/archive/run").status_code == 405
