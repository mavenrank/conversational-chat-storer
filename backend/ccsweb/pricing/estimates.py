"""Offline API equivalents. Read request usage, never price a cumulative context tier."""

from __future__ import annotations

import json
import os
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from ccsweb.models import SessionDetail, SessionSummary, Usage
from ccsweb.models.session import CostEstimate
from ccsweb.pricing.catalog import catalog, overrides, price_with
from ccsweb.sources.codex import _usage
from ccsweb.util.jsonio import AppendedLines, iter_jsonl


def prices_from() -> str:
    """Date of the price lists in use (``none`` before the first download)."""
    return catalog().version


def included(model: str | None) -> bool:
    """A model the subscription includes and the API does not sell."""
    return bool(model) and model in overrides().get("included", {})


def price_request(
    model: str | None, provider: str | None, usage: Usage, tiered: bool = True
) -> float | None:
    """API price of one request. ``tiered=False`` prices summed totals at base rates."""
    return price_with(catalog(), model, provider, usage, tiered)


def estimate(
    requests: Iterable[tuple[str | None, str | None, Usage]], expected_usage: Usage | None = None
) -> CostEstimate:
    result = CostEstimate(
        rates_verified_at=prices_from(), calculated_at=datetime.now(UTC).isoformat()
    )
    total = 0.0
    unknown = set()
    free = set()
    observed = Usage()
    for model, provider, usage in requests:
        if usage.total_tokens == 0:
            continue
        observed = observed + usage
        cost = price_request(model, provider, usage)
        if cost is None and included(model):
            free.add(model)
        elif cost is None:
            result.unpriced_requests += 1
            unknown.add(model or "Unknown model")
        else:
            result.priced_requests += 1
            total += cost
    result.estimated_usd = round(total, 6) if result.priced_requests else None
    result.unpriced_models = sorted(unknown)
    result.included_models = sorted(free)
    fields = (
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "thinking_tokens",
        "cache_write_tokens",
        "cache_write_1h_tokens",
    )
    result.missing_usage_tokens = observed.tool_tokens + (
        sum(max(0, getattr(expected_usage, key) - getattr(observed, key)) for key in fields)
        if expected_usage
        else 0
    )
    result.no_usage = observed.total_tokens == 0 and (
        expected_usage is None or expected_usage.total_tokens == 0
    )
    result.complete = result.no_usage or bool(
        (result.priced_requests or free)
        and not result.unpriced_requests
        and not result.missing_usage_tokens
    )
    return result


_DEFAULT_PROVIDER = {"claude": "anthropic", "codex": "openai", "gemini": "google"}
#: Placeholder ids tools write for turns no model produced.
_NOT_A_MODEL = {"<synthetic>"}


def estimate_totals(summary: SessionSummary) -> CostEstimate:
    """Price a chat from its token totals when no per-request usage exists.

    Only possible when one priced model did all the work. Totals cannot say
    which request crossed a long-context tier, so base rates are used and the
    result is marked approximate.
    """
    result = CostEstimate(
        rates_verified_at=prices_from(),
        calculated_at=datetime.now(UTC).isoformat(),
        approximate=True,
    )
    usage = summary.usage
    if usage.total_tokens == 0:
        result.no_usage = result.complete = True
        result.approximate = False
        return result
    models = [m for m in summary.models if m not in _NOT_A_MODEL]
    result.included_models = sorted(m for m in models if included(m))
    paid = [m for m in models if not included(m)]
    if not paid and result.included_models:
        result.complete = True
        return result
    if len(paid) != 1:
        result.unpriced_requests = 1
        result.unpriced_models = sorted(paid) or ["Unknown model"]
        return result
    cost = price_request(paid[0], _DEFAULT_PROVIDER.get(summary.source), usage, tiered=False)
    if cost is None:
        result.unpriced_requests = 1
        result.unpriced_models = paid
        return result
    result.priced_requests = 1
    result.estimated_usd = round(cost, 6)
    result.complete = True
    return result


def transcript_requests(session: SessionDetail) -> Iterable[tuple[str | None, str | None, Usage]]:
    # Claude repeats one response's usage across split assistant records.
    requests = {}
    default = {"claude": "anthropic", "gemini": "google"}.get(session.source)
    for message in session.messages:
        if message.usage and message.role == "assistant":
            requests[message.request_id or message.id] = (
                message.model,
                message.provider or default,
                message.usage,
            )
    return requests.values()


def codex_requests(path: Path) -> Iterable[tuple[str | None, str | None, Usage]]:
    return codex_record_requests(iter_jsonl(path))


def codex_record_requests(
    records: Iterable[dict],
) -> Iterable[tuple[str | None, str | None, Usage]]:
    """Keep only usage tuples; modern ledgers supersede legacy events per turn."""
    model = None
    provider = "openai"
    turn = "legacy"
    modern = []
    legacy = []
    modern_turns = set()
    seen = set()
    previous = {}
    for record in records:
        kind = record.get("type")
        payload = record.get("payload") or {}
        turn = str(payload.get("turn_id") or turn)
        if kind == "session_meta":
            model = payload.get("model") or model
            provider = payload.get("model_provider") or provider
        elif kind == "turn_context":
            model = payload.get("model") or model
        elif kind == "token_usage_record":
            modern_turns.add(turn)
            request = payload.get("response_id")
            if request and request in seen:
                continue
            if request:
                seen.add(request)
            raw = payload.get("usage")
            if isinstance(raw, dict):
                modern.append((model, provider, _usage(raw)))
        elif payload.get("type") == "token_count":
            total = (payload.get("info") or {}).get("total_token_usage")
            if isinstance(total, dict):
                reset = any(v < previous.get(k, 0) for k, v in total.items() if isinstance(v, int))
                delta = {
                    k: max(0, v - (0 if reset else previous.get(k, 0)))
                    for k, v in total.items()
                    if isinstance(v, int)
                }
                previous = total
                legacy.append((turn, model, provider, _usage(delta)))
    return [*modern, *((m, p, u) for t, m, p, u in legacy if t not in modern_turns)]


@dataclass
class _Tail:
    """How far a growing transcript has been priced, so the next pass reads only the rest."""

    head: bytes
    offset: int
    lines: int
    requests: dict[str, tuple[str | None, str | None, Usage]]


_TAILS: OrderedDict[str, _Tail] = OrderedDict()
_TAILS_LOCK = Lock()
#: Transcripts remembered at once; a few are live at any time.
_TAILS_KEPT = 32
_HEAD_BYTES = 4096


def _claude_usage(record: dict, fallback: int, requests: dict) -> None:
    from ccsweb.sources.claude import _parse_usage

    if record.get("type") != "assistant":
        return
    message = record.get("message")
    if not isinstance(message, dict):
        return
    usage = _parse_usage(message.get("usage"))
    if usage is None:
        return
    key = str(record.get("requestId") or message.get("id") or fallback)
    requests[key] = (message.get("model"), "anthropic", usage)


def claude_requests(path: Path) -> Iterable[tuple[str | None, str | None, Usage]]:
    """One usage tuple per API response, read straight from the transcript.

    Building the whole rendered transcript just to price it was the slowest part
    of a cost refresh; usage only needs the assistant records. Transcripts only
    grow, so a chat an agent is writing is read from where the last pass stopped:
    a 150 MB chat costs its new lines, not 150 MB, each time it is repriced. A
    file that shrank or whose start changed is read again from the top.
    """
    requests: dict[str, tuple[str | None, str | None, Usage]] = {}
    if path.suffix != ".jsonl":
        for index, record in enumerate(iter_jsonl(path)):
            _claude_usage(record, index, requests)
        return requests.values()
    key = str(path)
    try:
        with open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
            size = os.fstat(handle.fileno()).st_size
            with _TAILS_LOCK:
                tail = _TAILS.get(key)
            if tail is not None and head.startswith(tail.head) and size >= tail.offset:
                requests, offset, lines = dict(tail.requests), tail.offset, tail.lines
            else:
                offset, lines = 0, 0
            appended = AppendedLines(handle, offset)  # a line being written waits
            for raw in appended:
                lines += 1
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    _claude_usage(record, lines, requests)
    except OSError:
        return requests.values()
    with _TAILS_LOCK:
        _TAILS[key] = _Tail(head, appended.end, lines, dict(requests))
        _TAILS.move_to_end(key)
        while len(_TAILS) > _TAILS_KEPT:
            _TAILS.popitem(last=False)
    rest = appended.rest.strip()
    if rest:  # a last line with no newline: count it now, read it again next time
        try:
            record = json.loads(rest)
        except ValueError:
            record = None
        if isinstance(record, dict):
            _claude_usage(record, lines + 1, requests)
    return requests.values()
