from threading import Event, Semaphore

import pytest

from ccsweb.models import Message, SessionDetail, SessionSummary, TextBlock, Usage
from ccsweb.pricing.estimates import (
    codex_record_requests,
    estimate,
    price_request,
    transcript_requests,
)
from ccsweb.pricing.service import CostService
from ccsweb.sources.claude import _parse_usage


def test_openai_cache_and_reasoning_are_disjoint_and_long_context_is_per_request():
    short = Usage(
        input_tokens=100_000, cached_tokens=172_000, output_tokens=200, thinking_tokens=100
    )
    assert price_request("gpt-6.1-sol", "openai", short) == pytest.approx(0.2202)
    long = short.model_copy(update={"cached_tokens": 172_001})
    assert price_request("gpt-6.1-sol", "openai", long) == pytest.approx(0.4389002)
    # The cumulative input is over the tier boundary but neither request is.
    assert estimate([("gpt-6.1-sol", "openai", short)] * 2).estimated_usd == pytest.approx(0.4404)


def test_unknown_models_remain_unpriced_and_free_tiers_cost_nothing():
    usage = Usage(input_tokens=1000)
    assert price_request("made-up-model", "openai", usage) is None
    assert price_request("made-up-model-free", "opencode", usage) == 0.0
    result = estimate([("made-up-model", "openai", usage), ("gpt-6.1-sol", "openai", usage)])
    assert result.estimated_usd == 0.002
    assert not result.complete
    assert result.unpriced_models == ["made-up-model"]
    assert estimate([]).estimated_usd is None


def test_claude_cache_writes_are_not_charged_as_reads_and_split_usage_is_deduped():
    usage = _parse_usage(
        {
            "input_tokens": 10,
            "output_tokens": 20,
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 200,
            "cache_creation": {"ephemeral_1h_input_tokens": 50},
        }
    )
    assert usage.cached_tokens == 100
    assert usage.cache_write_tokens == 150
    assert usage.cache_write_1h_tokens == 50
    assert usage.total_tokens == 330
    assert (Usage() + usage).cache_write_tokens == 150
    messages = [
        Message(
            id=str(i),
            request_id="request",
            role="assistant",
            model="claude-opus-5",
            usage=usage,
            blocks=[TextBlock(text="part")],
        )
        for i in range(2)
    ]
    session = SessionDetail(id="c", source="claude", messages=messages)
    result = estimate(transcript_requests(session))
    assert result.priced_requests == 1
    assert result.estimated_usd == pytest.approx(0.002038, abs=0.000001)


def test_codex_native_ledger_supersedes_legacy_events_and_preserves_model_switches():
    raw = {"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 20}
    records = [
        {"type": "turn_context", "payload": {"turn_id": "a", "model": "gpt-6.1-sol"}},
        {
            "type": "event_msg",
            "payload": {"type": "token_count", "info": {"total_token_usage": raw}},
        },
        {"type": "token_usage_record", "payload": {"response_id": "r", "usage": raw}},
        {"type": "token_usage_record", "payload": {"response_id": "r", "usage": raw}},
        {"type": "turn_context", "payload": {"turn_id": "b", "model": "gpt-6-luna"}},
        {"type": "token_usage_record", "payload": {"response_id": "s", "usage": raw}},
    ]
    requests = list(codex_record_requests(records))
    assert [m for m, _, _ in requests] == ["gpt-6.1-sol", "gpt-6-luna"]
    assert requests[0][2].input_tokens == 50
    assert estimate(requests).priced_requests == 2


def test_cost_service_preserves_recorded_zero_and_invalidates_changed_files(tmp_path):
    path = tmp_path / "chat.jsonl"
    path.write_text(
        '{"type":"session_meta","payload":{"model":"gpt-6.1-sol"}}\n'
        '{"type":"token_usage_record","payload":{"usage":{"input_tokens":100}}}\n'
    )
    summary = SessionSummary(id="codex:c", source="codex", source_path=str(path))
    recorded = SessionSummary(id="opencode:r", source="opencode", usage=Usage(cost_usd=0))

    class RegistryStub:
        def list_sessions(self, **kwargs):
            assert kwargs["include_approval_reviews"] is True
            return [summary, recorded]

        def get_session(self, id):
            raise AssertionError("Recorded cost must not trigger transcript loading")

    service = CostService(RegistryStub())
    service._calculate()
    assert service._stats["recorded_usd"] == 0
    assert service._stats["estimated_sessions"] == 1
    assert service._stats["unpriced_sessions"] == 0
    assert service.session(summary).estimated_usd == 0.0002
    # A detail may have fuller model/count information than its fast summary.
    assert service.session(summary.model_copy(update={"models": ["extra"]})) is not None
    path.write_text(path.read_text() + "\n")
    stale = service.session(summary)
    assert stale.estimated_usd == 0.0002
    assert stale.is_stale and not stale.complete
    service._calculate()
    assert not service.session(summary).is_stale


def test_missing_ledger_usage_and_unpriced_tool_tokens_make_estimates_partial():
    usage = Usage(input_tokens=100, output_tokens=20, tool_tokens=5)
    result = estimate(
        [("gpt-6.1-sol", "openai", usage)], expected_usage=Usage(input_tokens=200, output_tokens=20)
    )
    assert result.estimated_usd == 0.0004
    assert result.missing_usage_tokens == 105
    assert not result.complete


def test_failed_session_is_retried_without_requiring_a_file_change(tmp_path):
    path = tmp_path / "gemini.json"
    path.write_text("unchanged")
    summary = SessionSummary(id="gemini:c", source="gemini", source_path=str(path))

    class RegistryStub:
        fail = True

        def list_sessions(self, **kwargs):
            return [summary]

        def get_session(self, id):
            if self.fail:
                raise RuntimeError("Temporary read failure")
            return SessionDetail(
                id=id,
                source="gemini",
                messages=[
                    Message(
                        id="m",
                        role="assistant",
                        model="gemini-3-flash-preview",
                        provider="google",
                        usage=Usage(input_tokens=100),
                    )
                ],
            )

    registry = RegistryStub()
    service = CostService(registry)
    service._calculate()
    assert service._stats["failed_sessions"] == 1
    assert service.session(summary) is None
    registry.fail = False
    service._calculate()
    assert service._stats["failed_sessions"] == 0
    assert service.session(summary).complete


def test_refreshes_requested_during_a_pass_queue_exactly_one_more():
    entered, release = Event(), Event()
    finished = Semaphore(0)

    class RegistryStub:
        calls = 0

        def list_sessions(self, **kwargs):
            self.calls += 1
            entered.set()
            assert release.wait(2)
            return []

    class ObservedService(CostService):
        def _refresh(self):
            super()._refresh()
            finished.release()

    registry = RegistryStub()
    service = ObservedService(registry)
    service.min_gap_seconds = 0
    service._stats = {"recorded_usd": 2.0, "estimated_usd": 3.0, "processed_sessions": 7}
    refreshing = service.snapshot()
    assert refreshing["running"]
    assert refreshing["processed_sessions"] == 0
    # The previous totals stay visible while a pass runs.
    assert refreshing["recorded_usd"] == 2.0
    assert refreshing["estimated_usd"] == 3.0
    assert entered.wait(2)
    service.refresh()
    assert service.snapshot(force=True)["running"]
    assert registry.calls == 1
    release.set()
    assert finished.acquire(timeout=2) and finished.acquire(timeout=2)
    assert registry.calls == 2
    assert not finished.acquire(timeout=0.2)
    # Reading the totals does not reprice again right away.
    assert not service.snapshot()["running"]
    assert registry.calls == 2


def test_a_busy_chat_is_repriced_at_most_once_per_gap():
    finished = Semaphore(0)

    class RegistryStub:
        calls = 0

        def list_sessions(self, **kwargs):
            self.calls += 1
            return []

    class ObservedService(CostService):
        def _refresh(self):
            super()._refresh()
            finished.release()

    registry = RegistryStub()
    service = ObservedService(registry)
    service.min_gap_seconds = 0.3
    service.refresh()
    assert finished.acquire(timeout=2)
    for _ in range(5):
        service.refresh()  # file changes arriving every moment
    assert registry.calls == 1
    assert finished.acquire(timeout=2)
    assert registry.calls == 2
    assert not finished.acquire(timeout=0.5)


def test_recorded_model_spellings_find_the_same_price():
    usage = Usage(input_tokens=1_000_000)
    assert price_request("claude-opus-5-5", "anthropic", usage) == 4.0
    assert price_request("anthropic/claude-opus-5-5", "anthropic", usage) == 4.0
    assert price_request("claude-opus-5.5", "anthropic", usage) == 4.0
    assert price_request("claude-haiku-4-5-20251001", "anthropic", usage) == 1.0
    assert price_request("claude-sonnet-4.6", "anthropic", usage) == 3.0
    assert price_request("<synthetic>", "anthropic", usage) is None


def test_claude_costs_read_usage_once_per_request_without_building_a_transcript(tmp_path):
    import json

    from ccsweb.pricing.estimates import claude_requests

    usage = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 0}
    lines = [
        {"type": "user", "message": {"role": "user", "content": "hi"}},
        {
            "type": "assistant",
            "requestId": "r1",
            "message": {"model": "claude-opus-5-5", "usage": usage, "content": []},
        },
        {
            "type": "assistant",
            "requestId": "r1",
            "message": {"model": "claude-opus-5-5", "usage": usage, "content": []},
        },
    ]
    path = tmp_path / "s.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines))
    result = estimate(claude_requests(path))
    assert result.priced_requests == 1
    assert result.estimated_usd == round((1000 * 4 + 100 * 20) / 1_000_000, 6)


def test_cost_cache_survives_a_restart(tmp_path):
    path = tmp_path / "claude.jsonl"
    path.write_text("{}")
    summary = SessionSummary(id="gemini:c", source="gemini", source_path=str(path))
    reads = []

    class RegistryStub:
        def list_sessions(self, **kwargs):
            return [summary]

        def get_session(self, id):
            reads.append(id)
            return SessionDetail(
                id=id,
                source="gemini",
                messages=[
                    Message(
                        id="m",
                        role="assistant",
                        model="gemini-3-flash-preview",
                        provider="google",
                        usage=Usage(input_tokens=100),
                    )
                ],
            )

    cache = tmp_path / "cost-cache.json"
    CostService(RegistryStub(), cache_path=cache)._calculate()
    assert cache.exists() and len(reads) == 1
    restarted = CostService(RegistryStub(), cache_path=cache)
    restarted._calculate()
    assert len(reads) == 1
    assert restarted.session(summary).complete


def test_an_incomplete_estimate_from_another_machine_is_repriced_here():
    from ccsweb.models.session import CostEstimate

    usage = Usage(input_tokens=1_000_000)
    summary = SessionSummary(
        id="codex:remote",
        source="codex",
        title="t",
        message_count=1,
        usage=usage,
        models=["gpt-6.2-sol"],
        device="old-peer",
        cost_estimate=CostEstimate(unpriced_requests=1, unpriced_models=["gpt-6.2-sol"]),
    )

    class OneChat:
        def list_sessions(self, **_):
            return [summary]

    service = CostService(OneChat())
    service._refresh()
    priced = service.session(summary)
    assert priced.complete and priced.approximate and priced.estimated_usd == 2.0


def test_claude_costs_read_only_what_a_growing_transcript_added(tmp_path, monkeypatch):
    import json

    from ccsweb.pricing import estimates

    def record(request_id, tokens):
        usage = {"input_tokens": tokens, "output_tokens": 0, "cache_read_input_tokens": 0}
        message = {"model": "claude-opus-5-5", "usage": usage, "content": []}
        return json.dumps({"type": "assistant", "requestId": request_id, "message": message})

    def total(path):
        return sum(u.input_tokens for _m, _p, u in estimates.claude_requests(path))

    path = tmp_path / "live.jsonl"
    path.write_text(record("r1", 10) + "\n" + record("r2", 20) + "\n")
    assert total(path) == 30
    read_from = []
    real_open = open

    def watching_open(file, mode="r", *args, **kwargs):
        handle = real_open(file, mode, *args, **kwargs)
        if str(file) == str(path):
            real_seek = handle.seek
            handle.seek = lambda at, *a: read_from.append(at) or real_seek(at, *a)
        return handle

    monkeypatch.setattr("builtins.open", watching_open)
    with real_open(path, "a") as handle:
        handle.write(record("r3", 30) + "\n" + record("r4", 40))  # r4 still being written
    assert total(path) == 100
    assert read_from[-1] > 0  # picked up where the last pass stopped
    with real_open(path, "a") as handle:
        handle.write("\n")
    assert total(path) == 100  # r4 is not counted twice once its line ends

    path.write_text(record("x1", 5) + "\n")  # rewritten from the top
    assert total(path) == 5
    assert read_from[-1] == 0
