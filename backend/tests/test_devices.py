"""Machines: peers.json edits keep tokens write-only; the listing poll is unchanged."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from ccsweb.peers import Peer, load_peers, save_peer


def test_save_peer_keeps_other_keys_and_hides_the_token(tmp_path):
    path = tmp_path / "peers.json"
    path.write_text(
        json.dumps({"peers": [{"name": "old-mbp", "url": "http://h:8787", "poll_seconds": 300}]})
    )
    out = save_peer(path, "old-mbp", {"token": "s3cret", "enabled": False})
    assert "token" not in out and out["has_token"] is True
    saved = json.loads(path.read_text())["peers"][0]
    assert saved == {
        "name": "old-mbp",
        "url": "http://h:8787",
        "poll_seconds": 300,
        "token": "s3cret",
        "enabled": False,
    }
    peer = load_peers(path)[0]
    assert peer.enabled is False and peer.list_ttl_seconds == 300
    save_peer(path, "old-mbp", {"token": ""})
    assert "token" not in json.loads(path.read_text())["peers"][0]


def test_new_machine_needs_a_url(tmp_path):
    path = tmp_path / "peers.json"
    try:
        save_peer(path, "new", {})
    except ValueError:
        pass
    else:
        raise AssertionError("expected a ValueError")
    save_peer(path, "new", {"url": "http://new:8787"})
    assert json.loads(path.read_text())["peers"] == [{"name": "new", "url": "http://new:8787"}]


def test_put_device_edits_the_running_peer(tmp_path, monkeypatch):
    from ccsweb.api import routes
    from ccsweb.api.app import create_app

    path = tmp_path / "peers.json"
    path.write_text(json.dumps({"peers": [{"name": "mba", "url": "http://mba:8787"}]}))
    peer = Peer("mba", "http://mba:8787")
    monkeypatch.setattr(routes, "_peers_path", lambda: path)
    monkeypatch.setattr(routes._registry, "peers", [peer])
    added = []
    monkeypatch.setattr(routes._indexer, "add_peer", added.append)
    client = TestClient(
        create_app(),
        client=("127.0.0.1", 50000),
        base_url="http://127.0.0.1:8787",
        headers={"X-CCS-Request": "1"},
    )

    response = client.put("/api/devices/mba", json={"poll_seconds": 120, "token": "t"})
    assert response.status_code == 200
    assert "token" not in response.text.replace("has_token", "")
    mba = next(d for d in response.json() if d["name"] == "mba")
    assert mba["poll_seconds"] == 120 and mba["has_token"] is True
    assert peer.list_ttl_seconds == 120 and peer.token == "t"

    assert client.put("/api/devices/mba", json={"poll_seconds": 1}).status_code == 422
    assert client.put("/api/devices/bad name", json={"url": "http://x:1"}).status_code == 422
    assert client.put("/api/devices/new", json={"url": "http://new:8787"}).status_code == 200
    assert [p.name for p in added] == ["new"]
    assert client.get("/health").headers["X-CCS-Version"]


def test_other_machines_cannot_edit_devices(monkeypatch):
    from ccsweb.api import app as app_module
    from ccsweb.api.app import create_app

    monkeypatch.setattr(app_module, "allowed_clients", lambda: {"100.1.2.3"})
    remote = TestClient(create_app(), client=("100.1.2.3", 50000))
    assert remote.put("/api/devices/x", json={"url": "http://x:1"}).status_code == 405
