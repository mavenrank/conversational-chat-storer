"""Two hubs catch each other up: canonical ids, no echo, newer wins, nothing deleted."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

from ccsweb.archive import Archive
from ccsweb.hub import HubSync, canonical, localize, snapshot_manifest
from ccsweb.index import SessionIndex
from ccsweb.models import SessionDetail
from ccsweb.peers import Peer, PeerUnavailable
from ccsweb.private import Privacy
from ccsweb.registry import Registry

T0 = datetime(2026, 12, 20, tzinfo=UTC)


def chat(id: str, hours: int = 0, messages: int = 1, **kw) -> SessionDetail:
    return SessionDetail(
        id=id,
        source=id.removeprefix("@").split("/")[-1].split(":")[0],
        title=id,
        updated_at=T0 + timedelta(hours=hours),
        message_count=messages,
        **kw,
    )


class FakeHub(Peer):
    """The other hub, answering from its own archive."""

    def __init__(self, name: str, archive: Archive, device: str) -> None:
        super().__init__(name, f"http://{name}:8787")
        self.hub = True
        self.remote = archive
        self.device = device
        self.fetched: list[str] = []

    def archive_listing(self) -> dict:
        return {
            "device": self.device,
            "entries": [
                {"id": e.id, "content_hash": e.content_hash, "summary": e.summary}
                for e in self.remote.load_index().values()
            ],
        }

    def archived_session(self, remote_id: str):
        self.fetched.append(remote_id)
        return self.remote.load(remote_id)


def make_sync(archive: Archive, own: str, hub: Peer, privacy: Privacy | None = None) -> HubSync:
    privacy = privacy or Privacy(None)
    ready = threading.Event()
    ready.set()

    def public(rows):
        hidden = privacy.private_ids(list(rows))
        return [r for r in rows if r.id not in hidden]

    sync = HubSync(archive, own, lambda: [hub], public, ready)
    sync.pause = 0
    return sync


def test_ids_become_canonical_and_keep_third_machines():
    assert canonical("claude:a", "Fjora") == "@Fjora/claude:a"
    assert canonical("@notebook14/claude:b", "Fjora") == "@notebook14/claude:b"
    detail = chat("claude:a", subagents=[chat("claude:a-sub", parent_session_id="claude:a")])
    localize(detail, "Fjora")
    assert detail.id == "@Fjora/claude:a" and detail.device == "Fjora"
    assert detail.subagents[0].parent_session_id == "@Fjora/claude:a"


def test_catch_up_copies_missing_and_newer_never_echoes_or_deletes(tmp_path):
    fjora = Archive(tmp_path / "fjora")
    mba = Archive(tmp_path / "mba")
    fjora.store(chat("codex:own", hours=1))  # Fjora's own chat
    fjora.store(chat("@notebook14/claude:io", hours=2, device="notebook14"))
    fjora.store(chat("@friday-mba/claude:back", hours=3, device="friday-mba"))  # mba's own
    mba.store(chat("claude:back", hours=9))
    mba.store(chat("@notebook14/claude:io", hours=1, device="notebook14"))  # older copy
    mba.store(chat("@friday-mbp/opencode:keep", hours=1, device="friday-mbp"))

    hub = FakeHub("Fjora", fjora, "Fjora")
    copied = make_sync(mba, "friday-mba", hub).sync(hub)

    ids = set(mba.load_index())
    assert copied == 2
    assert "@Fjora/codex:own" in ids
    assert mba.summaries()["@Fjora/codex:own"].device == "Fjora"
    # The newer io copy replaced the older one; nothing came back as an echo.
    assert mba.summaries()["@notebook14/claude:io"].updated_at.hour == 2
    assert "@friday-mba/claude:back" not in ids and "claude:back" in ids
    # Nothing was deleted.
    assert "@friday-mbp/opencode:keep" in ids
    # A second round copies nothing: same or older everywhere.
    assert make_sync(mba, "friday-mba", hub).sync(hub) == 0
    assert hub.fetched == ["codex:own", "@notebook14/claude:io"]


def test_private_chats_never_travel(tmp_path):
    fjora = Archive(tmp_path / "fjora")
    mba = Archive(tmp_path / "mba")
    fjora.store(chat("claude:fleet", cwd="C:\\Users\\a\\Documents\\fleet"))
    fjora.store(chat("claude:fleet-sub", parent_session_id="claude:fleet"))
    fjora.store(chat("claude:work", cwd="C:\\Users\\a\\Repos\\x"))
    hub = FakeHub("Fjora", fjora, "Fjora")
    assert make_sync(mba, "friday-mba", hub).sync(hub) == 1
    assert set(mba.load_index()) == {"@Fjora/claude:work"}


def test_fallback_machines_are_polled_only_while_the_hub_is_down():
    hub = Peer("Fjora", "http://fjora:8787")
    mbp = Peer("friday-mbp", "http://mbp:8787")
    mbp.fallback_via = "Fjora"
    registry = Registry(peers=[hub, mbp], index=SessionIndex(None))
    # Not asked yet, or answering: the hub has it.
    assert mbp.suppressed()
    hub.unreachable_since = 0.0  # unreachable since long ago
    assert not mbp.suppressed()
    hub.unreachable_since = None
    assert mbp.suppressed()
    try:
        mbp.get_session("opencode:x")
    except PeerUnavailable:
        pass
    else:
        raise AssertionError("a handed-over machine must not be asked for transcripts")
    assert registry.peers == [hub, mbp]


def test_manifest_is_copied_weekly(tmp_path):
    archive = Archive(tmp_path / "archive")
    archive.store(chat("claude:a"))
    folder = tmp_path / "manifests"
    first = snapshot_manifest(archive, folder)
    assert first is not None and first.exists()
    assert snapshot_manifest(archive, folder) is None  # within the week


def test_manifest_leaves_private_chats_out(tmp_path):
    archive = Archive(tmp_path / "archive")
    archive.store(chat("claude:open"))
    archive.store(chat("claude:fleet"))
    path = snapshot_manifest(
        archive,
        tmp_path / "manifests",
        public=lambda rows: [r for r in rows if r.id != "claude:fleet"],
    )
    copied = json.loads(path.read_text(encoding="utf-8"))
    assert set(copied["entries"]) == {"claude:open"}
    assert "claude:fleet" not in path.read_text(encoding="utf-8")
