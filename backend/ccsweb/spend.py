"""What was actually paid, next to what the same usage would cost at API prices.

Token prices only say what usage would have cost on a pay-as-you-go API. Money
actually spent is subscriptions, and no chat store records those. The ledger
in ``~/.ccsweb/subscriptions.json`` is the source of truth for payments: it
starts from plans inferred from local history (marked unconfirmed, with no
amount) and the user fills in or corrects what they paid.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ccsweb.models import SessionSummary


class Subscription(BaseModel):
    provider: str
    plan: str = ""
    #: First and last billed month, ``YYYY-MM``; ``end`` empty means ongoing.
    start: str
    end: str = ""
    monthly_amount: float | None = None
    currency: str = "USD"
    #: False for plans inferred from history that the user has not checked.
    confirmed: bool = False
    note: str = ""

    @field_validator("start", "end")
    @classmethod
    def _month(cls, value: str) -> str:
        if value:
            year, _, month = value.partition("-")
            if not (
                len(year) == 4 and year.isdigit() and month.isdigit() and 1 <= int(month) <= 12
            ):
                raise ValueError("months are YYYY-MM")
            return f"{year}-{int(month):02d}"
        return value

    def months(self, today: date) -> list[str]:
        end = self.end or f"{today.year}-{today.month:02d}"
        result = []
        year, month = (int(p) for p in self.start.split("-"))
        while f"{year}-{month:02d}" <= end and len(result) < 240:
            result.append(f"{year}-{month:02d}")
            month += 1
            if month > 12:
                year, month = year + 1, 1
        return result


class Ledger(BaseModel):
    subscriptions: list[Subscription] = Field(default_factory=list)
    source: Literal["saved", "inferred"] = "inferred"


#: Plans the local history of every machine points to (December 2026 survey).
#: Amounts are unknown until the user enters what they were charged.
INFERRED = [
    Subscription(
        provider="GitHub Copilot",
        plan="Copilot (VS Code, then OpenCode)",
        start="2026-01",
        end="2026-05",
        note="Copilot chat Jan–Feb on Friday MBP; Copilot models in OpenCode Apr–May.",
    ),
    Subscription(
        provider="OpenCode Go",
        plan="Go",
        start="2026-03",
        end="2026-08",
        note="opencode-go models Mar–Jun on friday-mba and Jun–Aug on fjora.",
    ),
    Subscription(
        provider="ChatGPT / Codex",
        plan="Go, later Plus",
        start="2026-06",
        note="Codex rollouts record plan 'go' in June and 'plus' from October.",
    ),
    Subscription(
        provider="Claude",
        plan="Claude Code",
        start="2026-10",
        note="Opus 5 trial week in August; Claude Code daily on every machine from October.",
    ),
]


def provider_of(session: SessionSummary) -> str:
    """Which subscription a chat's usage falls under."""
    providers = set(session.providers)
    if session.source == "opencode":
        for key, label in (
            ("opencode-go", "OpenCode Go"),
            ("github-copilot", "GitHub Copilot"),
            ("openai", "ChatGPT / Codex"),
            ("openrouter", "OpenRouter"),
            ("anthropic", "Claude"),
        ):
            if key in providers:
                return label
        return "OpenCode Zen"
    return {
        "codex": "ChatGPT / Codex",
        "claude": "Claude",
        "gemini": "Gemini",
        "kilocode": "Kilocode",
    }.get(session.source, session.source)


def load(path: Path) -> Ledger:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Ledger(subscriptions=data.get("subscriptions", []), source="saved")
    except (OSError, ValueError, AttributeError):
        return Ledger(subscriptions=[s.model_copy() for s in INFERRED])


def save(path: Path, subscriptions: list[Subscription]) -> Ledger:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"subscriptions": [s.model_dump() for s in subscriptions]}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return Ledger(subscriptions=subscriptions, source="saved")


def report(ledger: Ledger, sessions: list[tuple[SessionSummary, float | None]], today: date):
    """Per-month paid amounts and API-equivalent value, by provider."""
    value: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    chats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for session, usd in sessions:
        stamp = session.created_at or session.updated_at
        if stamp is None:
            continue
        month = f"{stamp.year}-{stamp.month:02d}"
        provider = provider_of(session)
        if usd:
            value[month][provider] += usd
        if not (session.is_subagent or session.is_approval_review):
            chats[month][provider] += 1
    paid: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    unknown: dict[str, list[str]] = defaultdict(list)
    for sub in ledger.subscriptions:
        for month in sub.months(today):
            if sub.monthly_amount is None:
                unknown[month].append(sub.provider)
            else:
                paid[month][f"{sub.currency}"] += sub.monthly_amount
    months = sorted(set(value) | set(paid) | set(unknown) | set(chats))
    rows = [
        {
            "month": month,
            "paid": dict(paid[month]),
            "unknown_paid": unknown[month],
            "api_value_usd": round(sum(value[month].values()), 2),
            "api_value_by_provider": {k: round(v, 2) for k, v in value[month].items()},
            "chats_by_provider": dict(chats[month]),
        }
        for month in months
    ]
    totals_paid: dict[str, float] = defaultdict(float)
    for month in months:
        for currency, amount in paid[month].items():
            totals_paid[currency] += amount
    return {
        "ledger": ledger.model_dump(),
        "months": rows,
        "total_paid": {k: round(v, 2) for k, v in totals_paid.items()},
        "total_api_value_usd": round(sum(r["api_value_usd"] for r in rows), 2),
        "months_missing_amounts": sum(1 for r in rows if r["unknown_paid"]),
    }
