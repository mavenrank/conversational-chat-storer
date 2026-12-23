import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from ccsweb import delta
from ccsweb.models import SessionSummary

PROJECTS = {
    "app": "delta",
    "schema": 1,
    "machine": "fjora",
    "projects": [
        {
            "id": "repos",
            "name": "Repos",
            "url": "http://127.0.0.1:8765/#/project/repos",
            "roots": [{"machine": "fjora", "path": "C:\\Users\\F\\Repos", "git": False}],
        },
        {
            "id": "delta",
            "name": "Delta",
            "url": "http://127.0.0.1:8765/#/project/delta",
            "flags": ["unpushed"],
            "roots": [
                {
                    "machine": "fjora",
                    "path": "C:\\Users\\F\\Repos\\delta",
                    "norm": "c:/users/f/repos/delta",
                    "git": True,
                    "branch": "rework/lean",
                    "ahead": 3,
                },
                {"machine": "friday-mba", "path": "/Users/ananth/Repos/delta", "git": True},
            ],
        },
    ],
}


def link(tmp_path, monkeypatch, data=PROJECTS):
    monkeypatch.setattr(delta.shutil, "which", lambda _name: None)
    item = delta.DeltaLink(tmp_path / "delta.json", url="http://127.0.0.1:9/api/projects")
    item._install(data, '"e1"', "api")
    return item


def chat(id, cwd, device=None, **extra):
    return SessionSummary(
        id=id,
        source="claude",
        cwd=cwd,
        device=device,
        updated_at=datetime(2026, 12, 23, tzinfo=UTC),
        **extra,
    )


def test_normalise_matches_deltas_rule():
    assert delta.normalise("C:\\Users\\F\\Repos\\Delta\\") == "c:/users/f/repos/delta"
    assert delta.normalise("c:/Users/F/Repos") == "c:/users/f/repos"
    assert delta.normalise("/Users/Ananth/Repos/") == "/Users/Ananth/Repos"


def test_longest_folder_on_the_same_machine_wins(tmp_path, monkeypatch):
    item = link(tmp_path, monkeypatch)
    assert item.match(None, "c:/users/f/repos/delta/src").project["id"] == "delta"
    assert item.match(None, "C:\\Users\\F\\Repos\\deltax").project["id"] == "repos"
    assert item.match(None, "C:\\Users\\F\\Repos").project["id"] == "repos"
    assert item.match("friday-mba", "/Users/ananth/Repos/delta").project["id"] == "delta"
    # A Mac path is case-sensitive, and another machine's folders never match here.
    assert item.match("friday-mba", "/users/ananth/repos/delta") is None
    assert item.match("friday-mbp", "/Users/ananth/Repos/delta") is None


def test_activity_counts_chats_per_project(tmp_path, monkeypatch):
    item = link(tmp_path, monkeypatch)
    sessions = [
        chat("claude:a", "C:\\Users\\F\\Repos\\delta", client="t3-code"),
        chat("@friday-mba/codex:b", "/Users/ananth/Repos/delta", device="friday-mba"),
        chat("claude:c", "C:\\Users\\F\\elsewhere"),
    ]
    body = delta.activity(item, sessions, "http://localhost:5173")
    assert body["unmatched_count"] == 1 and body["delta_etag"] == '"e1"'
    project = body["projects"]["delta"]
    assert project["chat_count"] == 2
    assert project["machines"] == {"fjora": 1, "friday-mba": 1}
    assert project["clients"] == {"t3-code": 1, "unknown": 1}
    assert project["recent"][1]["url"] == "http://localhost:5173/chat/%40friday-mba%2Fcodex%3Ab"
    badges = delta.matches(item, sessions)
    assert badges["sessions"]["claude:a"]["branch"] == "rework/lean"
    assert badges["projects"]["delta"]["flags"] == ["unpushed"]


def test_last_copy_is_kept_when_delta_is_down(tmp_path, monkeypatch):
    item = link(tmp_path, monkeypatch)
    item._save_cache()
    assert item.refresh() is False  # API down, no CLI: nothing changes
    reopened = delta.DeltaLink(tmp_path / "delta.json", url="http://127.0.0.1:9/api/projects")
    assert reopened.origin == "cache"
    assert reopened.match(None, "C:\\Users\\F\\Repos\\delta").project["id"] == "delta"


def test_delta_endpoints_answer_only_this_machine(monkeypatch):
    from ccsweb.api.app import create_app

    app = create_app()
    local = TestClient(app, client=("127.0.0.1", 50000))
    response = local.get("/api/activity/by-project")
    assert response.status_code == 200 and "projects" in json.loads(response.content)
    etag = response.headers["ETag"]
    assert local.get("/api/activity/by-project", headers={"If-None-Match": etag}).status_code == 304
    from ccsweb.api import app as app_module

    monkeypatch.setattr(app_module, "allowed_clients", lambda: {"100.1.2.3"})
    remote = TestClient(app, client=("100.1.2.3", 50000))
    assert remote.get("/api/delta").status_code == 403


def test_the_built_app_answers_chat_links(tmp_path, monkeypatch):
    from ccsweb.api import app as app_module

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (tmp_path / "assets" / "a.js").write_text("x", encoding="utf-8")
    monkeypatch.setenv("CCSWEB_UI_DIR", str(tmp_path))
    client = TestClient(app_module.create_app(), client=("127.0.0.1", 50000))
    page = client.get("/chat/%40friday-mba%2Fcodex%3Ab")
    assert page.status_code == 200 and "app" in page.text
    asset = client.get("/assets/a.js")
    assert asset.text == "x" and "immutable" in asset.headers["cache-control"]
    assert client.get("/api/nope").status_code == 404
    assert client.get("/../secrets.txt").text == "<html>app</html>"


def test_activity_by_folder_groups_chats_per_machine_and_folder(tmp_path, monkeypatch):
    item = link(tmp_path, monkeypatch)
    sessions = [
        chat("claude:a", "C:\\Users\\F\\Repos\\delta"),
        chat("codex:b", "c:/users/f/repos/delta/", is_automated=True),
        chat("claude:c", ""),
    ]
    rows = delta.activity_by_folder(item, sessions, "http://x")
    assert len(rows) == 1
    assert rows[0]["chat_count"] == 2 and rows[0]["automated_count"] == 1
    assert rows[0]["last_chat"]["url"] == "http://x/chat/claude%3Aa"
