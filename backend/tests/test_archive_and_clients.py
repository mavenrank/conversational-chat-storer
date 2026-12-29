from datetime import datetime
from pathlib import Path

from ccsweb.archive import Archive
from ccsweb.index import SessionIndex
from ccsweb.models import Message, SessionDetail, SessionSummary, Usage
from ccsweb.pricing.estimates import estimate, estimate_totals
from ccsweb.registry import Registry
from ccsweb.sources.clients import cadence_job, describe, is_automated


def test_scripted_runs_are_told_apart_from_typed_chats():
    assert not is_automated("claude", "t3-code")
    assert not is_automated("claude", "claude-desktop")
    assert is_automated("claude", "sdk-cli")
    assert describe("claude", "sdk-cli") == "claude -p"
    assert not is_automated("codex", "Codex Desktop", "vscode")
    assert not is_automated("codex", "")  # older threads record no originator
    assert is_automated("codex", "codex_exec", "exec")
    assert is_automated("codex", "cadence_tutor", "vscode")
    cwd = r"C:\Users\me\Repos\cadence\.cadence\comparison-runtime"
    assert cadence_job(cwd) == (r"C:\Users\me\Repos\cadence", "comparison")
    assert describe("codex", "cadence_tutor", cwd) == "Cadence comparison"


def test_included_models_and_empty_chats_are_not_unpriced():
    review = estimate([("codex-auto-review", "openai", Usage(input_tokens=10, output_tokens=2))])
    assert review.complete and review.included_models == ["codex-auto-review"]
    assert review.estimated_usd is None
    empty = estimate([], expected_usage=Usage())
    assert empty.complete and empty.no_usage


def test_totals_price_single_model_chats_approximately():
    one = SessionSummary(
        id="a",
        source="codex",
        models=["gpt-6.1-terra"],
        usage=Usage(input_tokens=1_000_000, output_tokens=1_000_000),
    )
    priced = estimate_totals(one)
    assert priced.approximate and priced.complete
    assert priced.estimated_usd == 6.0  # $1 in + $5 out, no long-context tier on totals
    mixed = one.model_copy(update={"models": ["gpt-6.1-terra", "gpt-6.2-sol"]})
    assert not estimate_totals(mixed).complete


def _detail(id: str, text: str) -> SessionDetail:
    return SessionDetail(
        id=id,
        source="claude",
        title=text,
        updated_at=datetime(2026, 12, 1),
        message_count=1,
        messages=[Message(id="m", role="user")],
    )


class _Source:
    """Registry stand-in whose listing can lose chats, like Claude's 30-day cleanup."""

    def __init__(self, index: SessionIndex, archive: Archive):
        self.registry = Registry(index=index, archive=archive)
        self.details: dict[str, SessionDetail] = {}

    def show(self, *details: SessionDetail) -> None:
        self.details = {d.id: d for d in details}
        rows = [SessionSummary.model_validate(d.model_dump(exclude={"messages"})) for d in details]
        self.registry.index.replace(("", "claude"), rows)
        self.registry.index.mark_known(("", "claude"))
        self.registry._live_session = lambda id: self.details.get(id)


def test_backup_is_incremental_and_keeps_deleted_chats(tmp_path: Path):
    archive = Archive(tmp_path / "archive")
    source = _Source(SessionIndex(None), archive)
    source.show(_detail("claude:a", "first"), _detail("claude:b", "second"))
    first = archive.archive_all(source.registry)
    assert (first.added, first.unchanged) == (2, 0)
    again = archive.archive_all(source.registry)
    assert (again.added, again.unchanged) == (0, 2)

    source.show(_detail("claude:b", "second"))  # the tool deleted "a"
    listed = {s.id: s for s in source.registry.list_sessions()}
    assert listed["claude:a"].from_archive and not listed["claude:b"].from_archive
    restored = source.registry.get_session("claude:a")
    assert restored is not None and restored.from_archive and restored.title == "first"

    reopened = Archive(tmp_path / "archive")  # the manifest survives a restart
    assert set(reopened.summaries()) == {"claude:a", "claude:b"}


def test_openai_gateway_names_still_get_openai_rates():
    from ccsweb.pricing.estimates import price_request

    usage = Usage(input_tokens=100_000)  # under the 272k long-context tier
    assert price_request("gpt-6.2-sol", "openai_token_sharing", usage) == 0.2
    # Gateways use their own published price, falling back to the lab's.
    assert price_request("gpt-6.2-sol", "github-copilot", usage) == 0.2


def test_a_chat_still_being_written_is_backed_up_once_it_settles(tmp_path: Path):
    import threading
    from datetime import UTC, timedelta

    from ccsweb.archive import ArchiveWorker

    archive = Archive(tmp_path / "archive")
    source = _Source(SessionIndex(None), archive)
    worker = ArchiveWorker(archive, source.registry, threading.Event())

    def live(text: str, minutes_ago: float) -> SessionDetail:
        detail = _detail("claude:a", text)
        detail.updated_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
        return detail

    source.show(live("first", 1))
    assert worker.run().added == 1  # a chat with no copy yet is saved straight away

    source.show(live("still typing", 0.5))
    held = worker.run()
    assert (held.deferred, held.updated) == (1, 0)

    source.show(live("done", 11))  # quiet for longer than settle_seconds
    assert worker.run().updated == 1

    worker.refresh_seconds = 0  # a copy that is too old is refreshed even mid-chat
    source.show(live("busy again", 0.1))
    assert worker.run().updated == 1
