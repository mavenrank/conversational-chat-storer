"""Background, file-signature cached pricing so opening history stays fast."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, RLock, Thread, Timer
from time import monotonic

from ccsweb import quiet
from ccsweb.models import SessionSummary
from ccsweb.models.session import CostEstimate
from ccsweb.pricing.catalog import LISTS, catalog
from ccsweb.pricing.estimates import (
    claude_requests,
    codex_requests,
    estimate,
    estimate_totals,
    prices_from,
    transcript_requests,
)
from ccsweb.registry import Registry
from ccsweb.sources.codex_history import SEPARATOR as CODEX_HISTORY

logger = logging.getLogger(__name__)


CACHE_VERSION = 5


#: Pricing has no stop signal of its own; it is a daemon thread.
_NEVER = Event()


class CostService:
    """Prices every chat in the background.

    Results are cached per transcript signature and persisted to disk, so a
    restart only reprices chats that changed instead of rereading every
    transcript (hundreds of MB on a busy machine) on each launch.
    """

    def __init__(self, registry: Registry, cache_path: Path | None = None) -> None:
        self.registry = registry
        self.cache_path = cache_path
        #: Called after each completed pass, so listeners can announce new totals.
        self.on_done: Callable[[], None] | None = None
        self._lock = RLock()
        self._running = False
        self._pending = False
        self._timer: Timer | None = None
        self._last_refresh = float("-inf")
        self._cache: dict[str, tuple[tuple, CostEstimate]] = {}
        self._remote: dict[str, CostEstimate] = {}
        self._stats: dict = {}
        self._error: str | None = None
        #: Whether the cache on disk is behind the one in memory.
        self._unsaved = False
        self._priced_once = False
        self._load()

    def _load(self) -> None:
        if not self.cache_path:
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("version") != CACHE_VERSION or data.get("rates") != prices_from():
            return
        for key, (signature, value) in (data.get("sessions") or {}).items():
            try:
                self._cache[key] = _freeze(signature), CostEstimate.model_validate(value)
            except (TypeError, ValueError):
                continue

    def _save(self) -> None:
        if not self.cache_path:
            return
        with self._lock:
            if not self._unsaved:
                return  # nothing new: don't rewrite the whole file every pass
            self._unsaved = False
            payload = {
                "version": CACHE_VERSION,
                "rates": prices_from(),
                "sessions": {
                    key: [list(sig), est.model_dump(mode="json")]
                    for key, (sig, est) in self._cache.items()
                    if not est.is_stale
                },
            }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.cache_path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(temp, self.cache_path)
        except OSError:
            logger.warning("Could not save the cost cache", exc_info=True)
            with self._lock:
                self._unsaved = True

    #: A live chat changes every few seconds; reprice at most this often.
    min_gap_seconds = 15.0

    def refresh(self, now: bool = False) -> None:
        """Reprice soon; a request during a pass queues exactly one more pass."""
        with self._lock:
            if self._running:
                self._pending = True
                return
            wait = self.min_gap_seconds - (monotonic() - self._last_refresh)
            if not now and wait > 0:
                if self._timer is None:
                    self._timer = Timer(wait, self._timed_refresh)
                    self._timer.daemon = True
                    self._timer.start()
                return
            self._running = True
            self._last_refresh = monotonic()
            self._error = None
            self._stats = {**self._stats, "processed_sessions": 0}
            Thread(target=self._refresh, name="ccs-costs", daemon=True).start()

    def _timed_refresh(self) -> None:
        with self._lock:
            self._timer = None
        self.refresh(now=True)

    def snapshot(self, force: bool = False) -> dict:
        if force or monotonic() - self._last_refresh >= 300:
            self.refresh(now=force)
        with self._lock:
            return {
                "recorded_usd": 0.0,
                "estimated_usd": None,
                "session_count": 0,
                "processed_sessions": 0,
                "estimated_sessions": 0,
                "unpriced_sessions": 0,
                "approximate_sessions": 0,
                "no_usage_sessions": 0,
                "failed_sessions": 0,
                "unpriced_models": [],
                "included_models": [],
                "updated_at": None,
                **self._stats,
                "running": self._running,
                "error": self._error,
                "rates_verified_at": prices_from(),
                "sources": [
                    {"name": name, "url": url, "date": catalog().dates.get(name)}
                    for name, url in LISTS.items()
                ],
            }

    def session(self, summary: SessionSummary) -> CostEstimate | None:
        if summary.device is not None:
            with self._lock:
                remote = self._remote.get(summary.id)
            if remote:
                return remote.model_copy(deep=True)
            return summary.cost_estimate
        with self._lock:
            cached = self._cache.get(summary.id)
            if cached and cached[0] == self._signature(summary):
                return cached[1].model_copy(deep=True)
            if cached and cached[0][0] == summary.source_path:
                # A live chat keeps growing. Show its last priced snapshot explicitly as partial.
                return cached[1].model_copy(deep=True, update={"is_stale": True, "complete": False})
        return None

    def reprice_all(self) -> None:
        """New prices arrived: forget every cached cost and price again now."""
        with self._lock:
            self._cache.clear()
            self._remote.clear()
            self._unsaved = True
        self.refresh(now=True)

    @staticmethod
    def _signature(session: SessionSummary) -> tuple:
        return _freeze(CostService._raw_signature(session))

    @staticmethod
    def _raw_signature(session: SessionSummary) -> tuple:
        if session.source not in {"codex", "claude", "gemini"}:
            # One shared database (OpenCode) changes on every write anywhere, so its
            # file stamp says nothing about this chat; the chat's own figures do.
            return (
                session.source_path,
                str(session.updated_at),
                session.message_count,
                tuple(session.models),
                session.usage.model_dump_json(),
            )
        try:
            stat = Path(session.source_path).stat()
            file = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            file = ()
        return session.source_path, file

    def _refresh(self) -> None:
        try:
            # Prices can wait while the machine is busy; requests still read the cache.
            quiet.wait_until_idle(_NEVER, "pricing")
            started = monotonic()
            with quiet.heavy:
                self._calculate()
            if not self._priced_once:
                self._priced_once = True
                logger.info("Priced every chat in %.0f s", monotonic() - started)
        except Exception:  # noqa: BLE001 - surface background failure without breaking history
            logger.exception("Cost calculation failed")
            with self._lock:
                self._error = "Cost calculation failed. Use Recheck to retry."
        finally:
            with self._lock:
                self._running = False
                again, self._pending = self._pending, False
            if self.on_done:
                self.on_done()
            if again:
                self.refresh()  # respects the gap, so a busy chat is priced every 15 s

    def _calculate(self) -> None:
        sessions = self.registry.list_sessions(
            include_subagents=True, include_approval_reviews=True
        )
        stats = {
            "recorded_usd": 0.0,
            "estimated_usd": None,
            "session_count": len(sessions),
            "processed_sessions": 0,
            "estimated_sessions": 0,
            "unpriced_sessions": 0,
            "approximate_sessions": 0,
            "no_usage_sessions": 0,
            "failed_sessions": 0,
            "unpriced_models": [],
            "included_models": [],
            "updated_at": None,
        }
        estimated = 0.0
        free: set[str] = set()

        def tally(priced: CostEstimate) -> None:
            nonlocal estimated
            if priced.estimated_usd is not None:
                estimated += priced.estimated_usd
                stats["estimated_sessions"] += 1
            if priced.approximate and priced.estimated_usd is not None:
                stats["approximate_sessions"] += 1
            if priced.no_usage:
                stats["no_usage_sessions"] += 1
            if not priced.complete:
                stats["unpriced_sessions"] += 1
            unknown.update(priced.unpriced_models)
            free.update(priced.included_models)

        unknown = set()
        live_ids = set()
        for summary in sessions:
            if summary.device is not None and summary.usage.cost_usd is None:
                # Another machine prices its own files; an older or busy one may
                # send only totals, or an estimate from older prices that missed
                # models. Totals priced here still give an approximate figure.
                priced = summary.cost_estimate
                if priced is None or not priced.complete:
                    local = estimate_totals(summary)
                    if priced is None or local.complete:
                        priced = local
                tally(priced)
                with self._lock:
                    self._remote[summary.id] = priced
                stats["processed_sessions"] += 1
                continue
            if summary.usage.cost_usd is not None:
                stats["recorded_usd"] += summary.usage.cost_usd
            else:
                live_ids.add(summary.id)
                signature = self._signature(summary)
                with self._lock:
                    cached = self._cache.get(summary.id)
                if cached and cached[0] == signature:
                    priced = cached[1]
                else:
                    failed = False
                    try:
                        if summary.source == "codex" and CODEX_HISTORY in summary.source_path:
                            # Migrated threads keep no per-request usage.
                            requests = None
                        elif summary.source == "codex":
                            requests = codex_requests(Path(summary.source_path))
                        elif summary.source == "claude" and Path(summary.source_path).is_file():
                            requests = claude_requests(Path(summary.source_path))
                        else:
                            detail = self.registry.get_session(summary.id)
                            requests = transcript_requests(detail) if detail else []
                        priced = (
                            estimate_totals(summary)
                            if requests is None
                            else estimate(requests, expected_usage=summary.usage)
                        )
                    except Exception:  # noqa: BLE001 - isolate and retry unreadable sources
                        logger.exception("Could not calculate a session cost")
                        failed = True
                        stats["failed_sessions"] += 1
                        priced = CostEstimate(rates_verified_at=prices_from())
                    # A changing file keeps a marked snapshot and is recalculated next time.
                    if not failed:
                        if self._signature(summary) != signature:
                            priced.is_stale = True
                            priced.complete = False
                        with self._lock:
                            self._cache[summary.id] = signature, priced
                            self._unsaved = True
                tally(priced)
            stats["processed_sessions"] += 1
            stats["estimated_usd"] = round(estimated, 4) if stats["estimated_sessions"] else None
            stats["unpriced_models"] = sorted(unknown)
            stats["included_models"] = sorted(free)
            with self._lock:
                # Keep the previous completed totals visible while updating progress.
                self._stats = {
                    **self._stats,
                    "session_count": stats["session_count"],
                    "processed_sessions": stats["processed_sessions"],
                }
        stats["recorded_usd"] = round(stats["recorded_usd"], 4)
        stats["updated_at"] = datetime.now(UTC).isoformat()
        with self._lock:
            self._stats = stats
            kept = {key: value for key, value in self._cache.items() if key in live_ids}
            self._unsaved |= len(kept) != len(self._cache)
            self._cache = kept
        self._save()


def _freeze(value):
    """JSON round-trips tuples as lists; signatures must compare equal either way."""
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value
