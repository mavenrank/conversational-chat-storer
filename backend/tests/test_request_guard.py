"""DNS rebinding and cross-site writes are refused; the app's own requests pass."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ccsweb.api import app as app_module
from ccsweb.api.app import allowed_hosts, create_app


def _client(client=("127.0.0.1", 50000), base="http://127.0.0.1:8787"):
    return TestClient(create_app(), client=client, base_url=base)


def test_allowed_hosts_are_the_socket_and_loopback_names(monkeypatch):
    monkeypatch.setenv("CCSWEB_ALLOWED_HOSTS", "fjora.tail.ts.net")
    hosts = allowed_hosts(("100.104.186.2", 8787))
    assert {"127.0.0.1:8787", "localhost:8787", "[::1]:8787", "100.104.186.2:8787"} <= hosts
    assert "fjora.tail.ts.net:8787" in hosts
    assert "evil.example:8787" not in hosts and "100.104.186.2" not in hosts


def test_rebinding_host_is_refused():
    client = _client()
    assert client.get("/health").status_code == 200
    rebound = client.get("/health", headers={"Host": "evil.example:8787"})
    assert rebound.status_code == 421
    assert client.get("/health", headers={"Host": "localhost:8787"}).status_code == 200


def test_cross_site_writes_are_refused():
    client = _client()
    # A plain form post: no header, form body, foreign origin.
    form = client.post(
        "/api/archive/run",
        data={"x": "1"},
        headers={"Origin": "http://evil.example"},
    )
    assert form.status_code == 403
    # The header alone is not enough from a foreign origin...
    foreign = client.post(
        "/api/costs/refresh", headers={"X-CCS-Request": "1", "Origin": "http://evil.example"}
    )
    assert foreign.status_code == 403
    # ...nor with a body a form could send.
    text = client.put(
        "/api/spend/subscriptions",
        content="[]",
        headers={"X-CCS-Request": "1", "Content-Type": "text/plain"},
    )
    assert text.status_code == 403
    # No header at all.
    assert client.post("/api/costs/refresh").status_code == 403


def test_the_apps_own_writes_pass():
    client = _client()
    ok = client.post(
        "/api/costs/refresh",
        headers={"X-CCS-Request": "1", "Origin": "http://127.0.0.1:8787"},
    )
    assert ok.status_code == 200
    dev = client.post(
        "/api/costs/refresh",
        headers={"X-CCS-Request": "1", "Origin": "http://localhost:5173"},
    )
    assert dev.status_code == 200


def test_loopback_on_the_tailnet_socket_gets_peer_rules(monkeypatch):
    monkeypatch.setattr(app_module, "allowed_clients", lambda: set())
    monkeypatch.setattr(app_module, "access_token", lambda: "")
    app = create_app()

    async def call(scope_server):
        sent = []
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/costs/refresh",
            "raw_path": b"/api/costs/refresh",
            "query_string": b"",
            "headers": [
                (b"host", f"{scope_server[0]}:{scope_server[1]}".encode()),
                (b"x-ccs-request", b"1"),
            ],
            "client": ("127.0.0.1", 50000),
            "server": scope_server,
            "scheme": "http",
            "http_version": "1.1",
            "root_path": "",
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await app(scope, receive, send)
        return next(m["status"] for m in sent if m["type"] == "http.response.start")

    import asyncio

    assert asyncio.run(call(("100.104.186.2", 8787))) == 405
