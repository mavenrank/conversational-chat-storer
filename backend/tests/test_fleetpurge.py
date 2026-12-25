"""Fleet chats are exported for the fleet, then every CCS copy is removed."""

from __future__ import annotations

import json
import shutil
import sqlite3
import stat
import sys
from datetime import UTC, datetime

import pytest

from ccsweb.archive import Archive
from ccsweb.fleetpurge import export, purge, shred, survey
from ccsweb.fts import SearchIndex, documents
from ccsweb.models import Message, SessionDetail, SessionSummary
from ccsweb.models.blocks import TextBlock
from ccsweb.private import Privacy

T = datetime(2026, 11, 24, 9, 30, tzinfo=UTC)


def chat(id: str, source: str = "codex", **kw) -> SessionDetail:
    text = f"secret words of {id}"
    return SessionDetail(
        id=id,
        source=source,
        title=f"title of {id}",
        cwd="/Users/x/.t3/scratch/somewhere",
        created_at=T,
        updated_at=T,
        messages=[Message(id="u0", role="user", blocks=[TextBlock(text=text)], started_at=T)],
        **kw,
    )


@pytest.fixture
def home(tmp_path):
    home = tmp_path / ".ccsweb"
    (home / "archive").mkdir(parents=True)
    chats = [
        chat("codex:01a2-own"),  # pinned by its bare id
        chat("@notebook14/claude:5e1f-copy", source="claude", device="notebook14"),
        chat("opencode:ses_00ee", source="opencode"),  # pinned by full id
        chat("codex:sub-of-own", parent_session_id="codex:01a2-own", is_subagent=True),
        chat("codex:public-one"),
    ]
    archive = Archive(home / "archive")
    for detail in chats:
        archive.store(detail)
    (home / "manifests").mkdir()
    shutil.copy(home / "archive" / "index.json", home / "manifests" / "index-2026-12-23.json")
    search = SearchIndex(home / "search.sqlite")
    for detail in chats:
        search.put(detail.id, "h", documents(detail))
    with sqlite3.connect(home / "index.sqlite") as c:
        c.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, device TEXT NOT NULL, scope TEXT NOT NULL,"
            " digest TEXT NOT NULL, data TEXT NOT NULL)"
        )
        for detail in (chats[0], chats[4]):
            row = SessionSummary.model_validate(detail.model_dump(exclude={"messages"}))
            c.execute(
                "INSERT INTO sessions VALUES (?, '', 'local', 'd', ?)",
                (detail.id, row.model_dump_json()),
            )
    scans = {
        "entries": {
            "/h/.codex/sessions/rollout-2026-11-24T09-30-00-01a2-own.jsonl": {
                "summary": {"id": "01a2-own"}
            },
            "/h/.codex/sessions/rollout-x.jsonl": {"summary": {"id": "public-one"}},
        }
    }
    (home / "codex-scans.json").write_text(json.dumps(scans))
    costs = {"sessions": {"codex:01a2-own": {"usd": 1}, "codex:public-one": {"usd": 2}}}
    (home / "cost-cache.json").write_text(json.dumps(costs))
    (home / "private.json").write_text(
        json.dumps({"t3_threads": ["01a2-own", "5e1f-copy", "opencode:ses_00ee"]})
    )
    return home


def privacy(home):
    return Privacy(home / "private.json")


PRIVATE = {
    "codex:01a2-own",
    "@notebook14/claude:5e1f-copy",
    "opencode:ses_00ee",
    "codex:sub-of-own",
}


def test_survey_finds_every_copy(home):
    held = survey(home, privacy(home))
    assert held.private == PRIVATE
    counts = held.counts()
    assert counts["archive"] == 4
    assert counts["search"] == 4
    assert counts["listing_cache"] == 1
    assert counts["manifests"] == {"index-2026-12-23.json": 4}
    assert counts["codex_scan_cache"] == 1
    assert counts["cost_cache"] == 1
    assert counts["by_origin_provider"] == {
        "notebook14 / claude": 1,
        "this machine / codex": 2,
        "this machine / opencode": 1,
    }


def test_export_writes_the_fleet_import_format(home, tmp_path):
    held = survey(home, privacy(home))
    dest = tmp_path / "export"
    report = export(held, dest, "Fjora")
    assert report["exported"] == 4
    assert report["by_origin_provider"] == {
        "fjora / codex": 2,
        "fjora / opencode": 1,
        "notebook14 / claude": 1,
    }
    folder = dest / "notebook14-claude-5e1f-copy"
    meta = dict(
        line.split(": ", 1) if ": " in line else (line.rstrip(":"), "")
        for line in (folder / "meta.txt").read_text().splitlines()
    )
    assert meta["origin"] == "notebook14"
    assert meta["provider"] == "claude"
    assert meta["session"] == "5e1f-copy"  # bare provider id, no prefix
    assert meta["first"] == "2026-11-24T09:30:00Z"
    assert "secret words" in (folder / "chat.json").read_text()
    assert json.loads((folder / "summary.json").read_text())["id"] == "@notebook14/claude:5e1f-copy"
    assert (dest / "fjora-opencode-ses_00ee" / "meta.txt").exists()
    # The public chat is not exported.
    assert not any("public" in p.name for p in dest.iterdir())
    with pytest.raises(SystemExit):
        export(held, dest, "Fjora")  # never into a folder that already has files


def test_purge_removes_every_copy_and_keeps_the_rest(home):
    held = survey(home, privacy(home))
    done = purge(held)
    assert done["archive_files"] == 4
    after = survey(home, privacy(home)).counts()
    assert after["private_chats"] == 0
    assert after["archive"] == after["search"] == after["listing_cache"] == 0
    assert after["codex_scan_cache"] == after["cost_cache"] == 0
    # The public chat is untouched everywhere.
    index = json.loads((home / "archive" / "index.json").read_text())["entries"]
    assert set(index) == {"codex:public-one"}
    manifest = json.loads((home / "manifests" / "index-2026-12-23.json").read_text())["entries"]
    assert set(manifest) == {"codex:public-one"}
    assert len(list((home / "archive" / "sessions").rglob("*.json"))) == 1
    with sqlite3.connect(home / "search.sqlite") as c:
        assert {r[0] for r in c.execute("SELECT chat FROM indexed")} == {"codex:public-one"}
        assert {r[0] for r in c.execute("SELECT chat FROM fts")} == {"codex:public-one"}
    raw = (home / "search.sqlite").read_bytes()
    assert b"secret words of codex:01a2-own" not in raw  # not left in free pages
    with sqlite3.connect(home / "index.sqlite") as c:
        assert [r[0] for r in c.execute("SELECT id FROM sessions")] == ["codex:public-one"]
    assert list(json.loads((home / "codex-scans.json").read_text())["entries"]) == [
        "/h/.codex/sessions/rollout-x.jsonl"
    ]
    assert list(json.loads((home / "cost-cache.json").read_text())["sessions"]) == [
        "codex:public-one"
    ]
    # Running it again finds nothing more to do.
    assert purge(survey(home, privacy(home)))["archive_files"] == 0


def test_purge_scrubs_rows_the_server_already_dropped(home):
    # The server deleted a private listing row on its own, without secure_delete: the
    # bytes stay in a free page until something vacuums the file.
    with sqlite3.connect(home / "index.sqlite") as c:
        c.execute("PRAGMA secure_delete=OFF")
        c.execute(
            "INSERT INTO sessions VALUES ('codex:gone-earlier', '', 'local', 'd', ?)",
            ("leftover title of gone-earlier" * 50,),
        )
        c.commit()
        c.execute("DELETE FROM sessions WHERE id = 'codex:gone-earlier'")
    assert b"leftover title of gone-earlier" in (home / "index.sqlite").read_bytes()
    held = survey(home, privacy(home))
    held.live.clear()  # nothing left to delete in the listing cache
    purge(held)
    assert b"leftover title of gone-earlier" not in (home / "index.sqlite").read_bytes()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_purge_keeps_file_permissions(home):
    target = home / "archive" / "index.json"
    target.chmod(0o600)
    purge(survey(home, privacy(home)))
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_shred_only_touches_export_folders(home, tmp_path):
    dest = tmp_path / "export"
    export(survey(home, privacy(home)), dest, "Fjora")
    other = tmp_path / "unrelated"
    other.mkdir()
    (other / "keep.txt").write_text("keep")
    with pytest.raises(SystemExit):
        shred(other)
    assert (other / "keep.txt").exists()
    assert shred(dest) == 13  # 4 chats x 3 files, plus the marker
    assert not dest.exists()


def test_survey_finds_scan_entries_known_only_from_the_cache(home):
    scans = json.loads((home / "codex-scans.json").read_text())
    scans["entries"]["/h/.codex/sessions/rollout-only.jsonl"] = {"summary": {"id": "codex:9f-only"}}
    (home / "codex-scans.json").write_text(json.dumps(scans))
    pins = json.loads((home / "private.json").read_text())
    pins["t3_threads"].append("9f-only")
    (home / "private.json").write_text(json.dumps(pins))
    held = survey(home, privacy(home))
    assert "codex:9f-only" in held.private
    assert held.counts()["codex_scan_cache"] == 2
    assert held.counts()["by_origin_provider"]["this machine / codex"] == 3
    purge(held)
    assert "rollout-only" not in (home / "codex-scans.json").read_text()
