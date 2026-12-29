"""Exact Codex thread summaries, computed once in the background and kept on disk.

Listing must stay fast, so the index reads only the head and tail of a rollout.
That cannot count messages: an exact count needs the whole transcript, and
Codex keeps about a gigabyte of compressed history. Rather than make the reader
open every thread, a single background worker reads each changed thread once,
newest first, and records its exact summary keyed by the file's (mtime, size).
The cache survives restarts, so only threads that changed since are re-read.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ccsweb.models import SessionSummary

# 2: summaries carry `ending`.
CACHE_VERSION = 2
Stamp = tuple[Any, ...]


class ScanCache:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[Stamp, SessionSummary]] = {}
        self._queue: dict[str, tuple[Stamp, Callable[[], SessionSummary | None], float]] = {}
        self._wake = threading.Event()
        self._worker: threading.Thread | None = None
        self._dirty = 0
        #: Bumped whenever a stored summary changes, so listings know to re-read.
        self.version = 0
        #: Ids of private chats among the given summaries. They stay in memory only:
        #: the file on disk never holds a private chat's summary.
        self.private: Callable[[list[SessionSummary]], set[str]] | None = None
        self._load()

    # Reads -----------------------------------------------------------------

    def get(self, key: str, stamp: Stamp) -> SessionSummary | None:
        with self._lock:
            entry = self._entries.get(key)
        if entry and entry[0] == stamp:
            return entry[1].model_copy(deep=True)
        return None

    def pending(self) -> int:
        with self._lock:
            return len(self._queue)

    # Writes ----------------------------------------------------------------

    def put(self, key: str, stamp: Stamp, summary: SessionSummary) -> None:
        """Record a summary computed elsewhere (an opened chat is fully read anyway)."""
        summary = summary.model_copy(deep=True)
        summary.counts_exact = True
        with self._lock:
            entry = self._entries.get(key)
            if entry and entry[0] == stamp:
                return
            self._entries[key] = stamp, summary
            self._queue.pop(key, None)
            self._dirty += 1
            self.version += 1

    def request(
        self, key: str, stamp: Stamp, compute: Callable[[], SessionSummary | None], priority: float
    ) -> None:
        """Ask for an exact summary; larger ``priority`` (recency) is computed first."""
        with self._lock:
            queued = self._queue.get(key)
            if queued and queued[0] == stamp:
                return
            self._queue[key] = stamp, compute, priority
        if self.path is not None:
            self._ensure_worker()
            self._wake.set()

    def prune(self, live: set[str]) -> None:
        with self._lock:
            stale = [k for k in self._entries if k not in live]
            for key in stale:
                del self._entries[key]
            for key in [k for k in self._queue if k not in live]:
                del self._queue[key]
            self._dirty += len(stale)
            self.version += bool(stale)

    def drain(self) -> None:
        """Compute everything queued on the calling thread (tests, one-shot tools)."""
        while self._step():
            pass
        self._save()

    # Worker ----------------------------------------------------------------

    def _ensure_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._run, name="codex-scans", daemon=True)
        self._worker.start()

    def _run(self) -> None:
        while True:
            self._wake.wait(timeout=30)
            self._wake.clear()
            done = 0
            while self._step():
                done += 1
                if done % 25 == 0:
                    self._save()
            self._save()

    def _step(self) -> bool:
        with self._lock:
            if not self._queue:
                return False
            key = max(self._queue, key=lambda k: self._queue[k][2])
            stamp, compute, _ = self._queue.pop(key)
        try:
            summary = compute()
        except Exception:  # one unreadable thread must not stop the rest
            summary = None
        if summary is not None:
            summary.counts_exact = True
            with self._lock:
                self._entries[key] = stamp, summary
                self._dirty += 1
                self.version += 1
        return True

    # Persistence -----------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
            return
        for key, entry in (data.get("entries") or {}).items():
            try:
                stamp = tuple(entry["stamp"])
                summary = SessionSummary.model_validate(entry["summary"])
            except (KeyError, TypeError, ValueError):
                continue
            self._entries[key] = stamp, summary

    def _save(self) -> None:
        if self.path is None:
            return
        with self._lock:
            if not self._dirty:
                return
            entries = dict(self._entries)
            self._dirty = 0
        hidden: set[str] = set()
        if self.private is not None and entries:
            try:
                hidden = self.private([summary for _, summary in entries.values()])
            except Exception:  # unsure what is private: write nothing this round
                with self._lock:
                    self._dirty += 1
                return
        payload = {
            "version": CACHE_VERSION,
            "entries": {
                key: {"stamp": list(stamp), "summary": summary.model_dump(mode="json")}
                for key, (stamp, summary) in entries.items()
                if summary.id not in hidden
            },
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            with self._lock:
                self._dirty += 1
