from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from time import sleep

from ccsweb.models import Message, SessionDetail, SessionSummary
from ccsweb.registry import Registry
from ccsweb.sources.base import SourceAdapter


class CountingAdapter(SourceAdapter):
    source_id = "codex"
    display_name = "Codex"
    calls = 0

    @staticmethod
    def default_root():
        from pathlib import Path

        return Path(__file__).parent

    def list_sessions(self):
        self.calls += 1
        sleep(0.02)  # overlapping initial HTTP requests
        return [SessionSummary(id="native", source="codex", fork_of="parent")]

    def get_session(self, session_id):
        return None


def test_concurrent_initial_requests_share_one_scan_and_keep_native_ids():
    adapter = CountingAdapter()
    registry = Registry(adapters={"codex": adapter})
    barrier = Barrier(3)

    def request(i):
        barrier.wait()
        return (
            registry.statuses() if i == 0 else registry.list_sessions(include_subagents=bool(i - 1))
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(request, range(3)))
    assert adapter.calls == 1
    listed = registry.list_sessions()[0]
    assert (listed.id, listed.fork_of) == ("codex:native", "codex:parent")
    # Requests read the index; only the indexer re-reads the source.
    registry.list_sessions()
    assert adapter.calls == 1
    registry.refresh_source("codex")
    assert adapter.calls == 2


def test_timestamp_serialization_is_utc_and_backups_round_trip_without_mixed_zones():
    local = datetime(2026, 10, 1, 17, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    summary = SessionSummary(id="chat", source="codex", created_at=local)
    message = Message(id="m", role="user", started_at=local, completed_at=local)
    assert summary.model_dump(mode="json")["created_at"] == "2026-10-01T11:30:00Z"
    assert message.model_dump(mode="json")["started_at"] == "2026-10-01T11:30:00Z"
    restored = SessionSummary.model_validate_json(summary.model_dump_json())
    assert restored.created_at == datetime(2026, 10, 1, 11, 30)
    assert restored.created_at.tzinfo is None


def test_approval_reviews_and_agents_have_independent_visibility_and_global_links():
    parent = SessionSummary(id="parent", source="codex")
    agent = SessionSummary(id="agent", source="codex", is_subagent=True, parent_session_id="parent")
    review = SessionSummary(
        id="review", source="codex", is_approval_review=True, parent_session_id="parent"
    )

    class Adapter(CountingAdapter):
        def list_sessions(self):
            return [parent, agent, review]

        def get_session(self, id):
            return SessionDetail(
                **parent.model_dump(), subagents=[agent], approval_reviews=[review]
            )

    registry = Registry(adapters={"codex": Adapter()})
    assert [s.id for s in registry.list_sessions()] == ["codex:parent"]
    assert {s.id for s in registry.list_sessions(include_subagents=True)} == {
        "codex:parent",
        "codex:agent",
    }
    assert {s.id for s in registry.list_sessions(include_approval_reviews=True)} == {
        "codex:parent",
        "codex:review",
    }
    assert len(registry.list_sessions(include_subagents=True, include_approval_reviews=True)) == 3
    detail = registry.get_session("codex:parent")
    assert detail.approval_reviews[0].id == "codex:review"
    assert detail.approval_reviews[0].parent_session_id == "codex:parent"
    assert registry.statuses()[0].session_count == 1


def test_a_growing_claude_transcript_is_scanned_from_where_it_stopped(tmp_path, monkeypatch):
    import json

    from ccsweb.sources import claude

    monkeypatch.setattr(claude, "_RESUME_FROM_BYTES", 0)

    def line(kind, n, **extra):
        record = {"type": kind, "uuid": f"u{n}", "timestamp": f"2026-12-01T10:00:{n:02d}Z"}
        if kind == "user":
            record["message"] = {"role": "user", "content": f"prompt {n}"}
        else:
            usage = {"input_tokens": 10, "output_tokens": 1}
            record["requestId"] = f"r{n}"
            record["message"] = {"model": "claude-opus-5-5", "usage": usage, "content": []}
        record.update(extra)
        return json.dumps(record) + "\n"

    path = tmp_path / "live.jsonl"
    path.write_text(line("user", 1) + line("assistant", 2))
    first, resume = claude._scan_growing(path, None)
    assert (first.turns, first.title) == (2, "prompt 1")

    with open(path, "a") as handle:
        handle.write(line("user", 3) + line("assistant", 4) + line("assistant", 5)[:-1])
    grown, resume = claude._scan_growing(path, resume)
    whole = claude._scan(path)
    for field in ("turns", "user_turns", "usage", "last_at", "root_uuid", "title", "models"):
        assert getattr(grown, field) == getattr(whole, field), field
    assert grown.turns == 5  # the unfinished last line counts now...
    with open(path, "a") as handle:
        handle.write("\n")
    again, _ = claude._scan_growing(path, resume)
    assert again.turns == 5 and again.usage.input_tokens == 30  # ...and not twice later

    path.write_text(line("user", 9))  # rewritten from the top
    fresh, _ = claude._scan_growing(path, resume)
    assert (fresh.turns, fresh.title) == (1, "prompt 9")
