"""Subscription ledger and the paid-versus-API-value report."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from ccsweb import spend
from ccsweb.models import SessionSummary


def test_missing_ledger_starts_from_unconfirmed_inferred_plans(tmp_path):
    ledger = spend.load(tmp_path / "subscriptions.json")
    assert ledger.source == "inferred"
    assert ledger.subscriptions and not any(s.confirmed for s in ledger.subscriptions)
    assert all(s.monthly_amount is None for s in ledger.subscriptions)


def test_saved_ledger_round_trips_and_rejects_bad_months(tmp_path):
    path = tmp_path / "subscriptions.json"
    sub = spend.Subscription(provider="Claude", start="2026-10", monthly_amount=20, confirmed=True)
    spend.save(path, [sub])
    loaded = spend.load(path)
    assert loaded.source == "saved" and loaded.subscriptions == [sub]
    with pytest.raises(ValueError):
        spend.Subscription(provider="x", start="October")


def test_report_sets_paid_months_against_api_value_by_provider():
    go = SessionSummary(
        id="a", source="opencode", providers=["opencode-go"], created_at=datetime(2026, 5, 3)
    )
    zen = SessionSummary(
        id="b", source="opencode", providers=["opencode"], created_at=datetime(2026, 5, 9)
    )
    ledger = spend.Ledger(
        subscriptions=[
            spend.Subscription(
                provider="OpenCode Go", start="2026-04", end="2026-05", monthly_amount=10
            ),
            spend.Subscription(provider="Claude", start="2026-05"),
        ]
    )
    result = spend.report(ledger, [(go, 4.5), (zen, None)], date(2026, 6, 15))
    may = next(m for m in result["months"] if m["month"] == "2026-05")
    assert may["paid"] == {"USD": 10}
    assert may["unknown_paid"] == ["Claude"]
    assert may["api_value_by_provider"] == {"OpenCode Go": 4.5}
    assert may["chats_by_provider"] == {"OpenCode Go": 1, "OpenCode Zen": 1}
    assert result["total_paid"] == {"USD": 20}
    assert result["months_missing_amounts"] == 2  # Claude in May and June
