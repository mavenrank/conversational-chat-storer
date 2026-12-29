"""The change-only listing feed other machines poll."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime

from ccsweb.index import SessionIndex
from ccsweb.models import SessionSummary
from ccsweb.sync import SyncFeed


def summary(sid: str, title: str = "t") -> SessionSummary:
    return SessionSummary(
        id=sid, source="codex", title=title, updated_at=datetime(2026, 12, 1, tzinfo=UTC)
    )


def feed_over(rows: dict[str, SessionSummary], prices: dict[str, object] | None = None):
    index = SessionIndex(None)
    index.replace(("", "codex"), rows.values())
    prices = prices if prices is not None else {}
    feed = SyncFeed(index, lambda: list(rows.values()), lambda s: prices.get(s.id))
    feed.rebuild_gap = 0.0
    return index, feed


def test_first_poll_resets_then_idle_polls_are_empty():
    rows = {"codex:a": summary("codex:a"), "codex:b": summary("codex:b")}
    _index, feed = feed_over(rows)
    first = feed.poll("")
    assert first.reset
    assert sorted(s.id for s in first.changed) == ["codex:a", "codex:b"]
    again = feed.poll(first.cursor)
    assert again.empty
    assert again.cursor == first.cursor


def test_only_changed_and_removed_rows_are_sent():
    rows = {"codex:a": summary("codex:a"), "codex:b": summary("codex:b")}
    index, feed = feed_over(rows)
    cursor = feed.poll("").cursor
    rows["codex:a"] = summary("codex:a", "renamed")
    del rows["codex:b"]
    index.replace(("", "codex"), rows.values())
    answer = feed.poll(cursor)
    assert not answer.reset
    assert [s.id for s in answer.changed] == ["codex:a"]
    assert answer.removed == ["codex:b"]
    assert feed.poll(answer.cursor).empty


def test_a_repriced_chat_counts_as_changed():
    rows = {"codex:a": summary("codex:a")}
    prices: dict[str, object] = {}
    index, feed = feed_over(rows, prices)
    cursor = feed.poll("").cursor

    class Price:
        def model_dump_json(self):
            return '{"usd": 1}'

    prices["codex:a"] = Price()
    index.touch()
    assert [s.id for s in feed.poll(cursor).changed] == ["codex:a"]


def test_foreign_or_impossible_cursors_get_a_reset():
    rows = {"codex:a": summary("codex:a")}
    _index, feed = feed_over(rows)
    cursor = feed.poll("").cursor
    boot, _, seq = cursor.partition(".")
    assert feed.poll(f"other.{seq}").reset
    assert feed.poll(f"{boot}.{int(seq) + 5}").reset
    assert feed.poll(f"{boot}.junk").reset
    assert not feed.poll(cursor).reset


def test_a_waiting_poll_answers_as_soon_as_something_changes():
    rows = {"codex:a": summary("codex:a")}
    index, feed = feed_over(rows)
    cursor = feed.poll("").cursor

    def change():
        time.sleep(0.3)
        rows["codex:c"] = summary("codex:c")
        index.replace(("", "codex"), rows.values())

    threading.Thread(target=change, daemon=True).start()
    started = time.monotonic()
    answer = feed.poll(cursor, wait=10)
    assert time.monotonic() - started < 5
    assert [s.id for s in answer.changed] == ["codex:c"]


def test_a_waiting_poll_with_no_change_returns_empty_at_the_deadline():
    rows = {"codex:a": summary("codex:a")}
    _index, feed = feed_over(rows)
    cursor = feed.poll("").cursor
    started = time.monotonic()
    assert feed.poll(cursor, wait=0.3).empty
    assert 0.25 <= time.monotonic() - started < 3
