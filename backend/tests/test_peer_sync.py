"""A peer asks another machine for changes only, and copes with older machines."""

from __future__ import annotations

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ccsweb.peers import NoSyncFeed, Peer

ROW = {"id": "codex:a", "source": "codex", "title": "t", "updated_at": "2026-12-20T10:00:00Z"}


def serve(handler_body):
    seen: list[tuple[str, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            seen.append((self.path, dict(self.headers)))
            status, headers, body = handler_body(self.path, self.headers)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", seen


@pytest.fixture
def servers():
    started = []
    yield lambda body: started.append(serve(body)) or started[-1][1:]
    for server, *_ in started:
        server.shutdown()


def test_sync_asks_for_changes_since_a_cursor_and_takes_gzip(servers):
    def body(path, headers):
        assert path.startswith("/api/sync/sessions?")
        data = json.dumps(
            {"cursor": "b.2", "reset": False, "changed": [ROW], "removed": ["codex:z"]}
        )
        return 200, {"Content-Encoding": "gzip"}, gzip.compress(data.encode())

    url, seen = servers(body)
    answer = Peer("mba", url).sync("b.1", 5)
    assert answer.cursor == "b.2" and not answer.reset
    assert [s.id for s in answer.changed] == ["@mba/codex:a"]
    assert answer.removed == ["@mba/codex:z"]
    path, headers = seen[0]
    assert "since=b.1" in path and "wait=5" in path
    assert "gzip" in headers.get("Accept-Encoding", "")


def test_an_older_machine_without_the_feed_says_so(servers):
    url, _ = servers(lambda path, headers: (404, {}, b""))
    with pytest.raises(NoSyncFeed):
        Peer("mba", url).sync("", 5)


def test_an_unreachable_machine_is_offline_not_an_error():
    peer = Peer("gone", "http://127.0.0.1:9", timeout_seconds=1)
    assert peer.sync("", 0) is None
    assert not peer.status().online


def test_whole_listings_are_revalidated_with_etags(servers):
    def body(path, headers):
        if headers.get("If-None-Match") == '"v1"':
            return 304, {"ETag": '"v1"'}, b""
        return 200, {"ETag": '"v1"'}, json.dumps([ROW]).encode()

    url, seen = servers(body)
    peer = Peer("mba", url)
    assert [s.id for s in peer.fetch()] == ["@mba/codex:a"]
    assert [s.id for s in peer.fetch()] == ["@mba/codex:a"]  # served from the 304
    assert seen[1][1].get("If-None-Match") == '"v1"'


class ScriptedPeer:
    """Answers ``sync`` from a script, then stops the loop."""

    name = "mba"
    enabled = True
    list_ttl_seconds = 60

    def __init__(self, script, stop):
        self.script = list(script)
        self.stop = stop
        self.asked: list[str] = []
        self.count = None

    def suppressed(self):
        return False

    def status(self):
        from types import SimpleNamespace

        return SimpleNamespace(online=True)

    def note_count(self, count):
        self.count = count

    def sync(self, cursor, wait):
        self.asked.append(cursor)
        if not self.script:
            self.stop.set()
            return None
        step = self.script.pop(0)
        if step == "old":
            raise NoSyncFeed(self.name)
        return step


def _rows(*ids):
    from ccsweb.models import SessionSummary

    return [SessionSummary(id=f"@mba/{i}", source="codex", device="mba") for i in ids]


def test_the_peer_loop_applies_changes_and_follows_the_cursor():
    from ccsweb.index import Indexer
    from ccsweb.peers import SyncAnswer
    from ccsweb.registry import Registry

    registry = Registry()
    indexer = Indexer(registry.index, registry)
    indexer.min_sync_gap = indexer.poll_floor = 0
    peer = ScriptedPeer(
        [
            SyncAnswer("b.1", True, _rows("codex:a", "codex:b"), []),
            SyncAnswer("b.2", False, _rows("codex:c"), ["@mba/codex:a"]),
            SyncAnswer("b.2", False, [], []),
        ],
        indexer._stop,
    )
    indexer._peer_loop(peer)
    assert peer.asked == ["", "b.1", "b.2", "b.2"]
    assert sorted(s.id for s in registry.index.sessions()) == ["@mba/codex:b", "@mba/codex:c"]
    assert peer.count == 2


def test_the_peer_loop_falls_back_to_whole_listings_for_older_machines(monkeypatch):
    from ccsweb.index import Indexer
    from ccsweb.registry import Registry

    registry = Registry()
    indexer = Indexer(registry.index, registry)
    indexer.poll_floor = 0
    peer = ScriptedPeer(["old"], indexer._stop)
    refreshed = []

    def refresh(p):
        refreshed.append(p.name)
        indexer._stop.set()
        return []

    monkeypatch.setattr(indexer, "refresh_peer", refresh)
    indexer._peer_loop(peer)
    assert refreshed == ["mba"]
