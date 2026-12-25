"""The Codex scan cache never writes a private chat's summary to disk."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from ccsweb.models import SessionSummary
from ccsweb.registry import Registry
from ccsweb.sources.codex import CodexAdapter
from ccsweb.sources.codex_scans import ScanCache

T = datetime(2026, 11, 24, 9, 30, tzinfo=UTC)


def summary(id: str) -> SessionSummary:
    return SessionSummary(id=id, source="codex", title=f"title of {id}", created_at=T, updated_at=T)


def test_private_summaries_stay_in_memory(tmp_path):
    path = tmp_path / "codex-scans.json"
    cache = ScanCache(path)
    cache.private = lambda rows: {r.id for r in rows if r.id == "codex:fleet"}
    cache.put("/h/a.jsonl", (1, 2), summary("codex:fleet"))
    cache.put("/h/b.jsonl", (1, 2), summary("codex:public"))
    cache.drain()
    on_disk = json.loads(path.read_text())["entries"]
    assert list(on_disk) == ["/h/b.jsonl"]
    assert "title of codex:fleet" not in path.read_text()
    assert cache.get("/h/a.jsonl", (1, 2)) is not None  # still served from memory


def test_unsure_privacy_writes_nothing(tmp_path):
    path = tmp_path / "codex-scans.json"
    cache = ScanCache(path)

    def broken(rows):
        raise RuntimeError("T3 state unreadable")

    cache.private = broken
    cache.put("/h/a.jsonl", (1, 2), summary("codex:fleet"))
    cache.drain()
    assert not path.exists()


def test_registry_wires_its_privacy_into_the_cache(tmp_path):
    adapter = CodexAdapter(tmp_path / "codex", scan_cache=tmp_path / "codex-scans.json")
    registry = Registry(adapters={"codex": adapter})
    assert adapter.scan_cache.private([summary("codex:x")]) == set()  # nothing private yet
    registry.private = lambda rows: {r.id for r in rows}
    assert adapter.scan_cache.private([summary("codex:x")]) == {"codex:x"}
