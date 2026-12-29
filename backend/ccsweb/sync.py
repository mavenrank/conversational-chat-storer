"""Change-only listing for other machines: "anything since cursor X?"

Another machine used to fetch this one's whole listing, every chat with its
price, on every poll: several megabytes a minute even when nothing changed.
Now it asks for changes since a cursor and gets back only the chats that changed
(and the ids that disappeared). When nothing changed the request waits on this
side, up to ``wait`` seconds, and answers the moment something does: an idle
pair of machines exchanges one tiny request every few minutes.

The feed is built from the in-memory session index, so answering never reads
a transcript. Each row's fingerprint is its index digest plus its price, so a
chat that was only repriced still counts as changed. Cursors are
``<boot>.<sequence>``; a cursor from an earlier run of this server, or one too
old to answer from, gets the whole listing once (``reset``).
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ccsweb.models import SessionSummary

#: Tombstones kept for ids that left the listing; older cursors get a reset.
MAX_TOMBSTONES = 5000


@dataclass
class Answer:
    cursor: str
    reset: bool = False
    changed: list[SessionSummary] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.reset or self.changed or self.removed)


class SyncFeed:
    #: A busy agent bumps the index every few seconds; fold changes in at most this often.
    rebuild_gap = 2.0
    #: The longest a request may wait for a change.
    max_wait = 300.0

    def __init__(
        self,
        index,
        rows: Callable[[], list[SessionSummary]],
        price: Callable[[SessionSummary], object | None] = lambda _s: None,
    ) -> None:
        self.index = index
        self._rows = rows
        self._price = price
        self._boot = secrets.token_hex(4)
        self._lock = threading.Lock()
        self._seq = 0
        self._floor = 0
        self._entries: dict[str, tuple[int, str]] = {}
        self._current: dict[str, SessionSummary] = {}
        self._removed: dict[str, int] = {}
        self._built: int | None = None
        self._built_at = 0.0

    # -- building --------------------------------------------------------------------------

    def _fingerprint(self, row: SessionSummary, digests: dict[str, str]) -> str:
        price = self._price(row)
        priced = price.model_dump_json() if hasattr(price, "model_dump_json") else ""
        base = digests.get(row.id) or row.model_dump_json()
        return hashlib.blake2b(f"{base}|{priced}".encode(), digest_size=12).hexdigest()

    def _refresh(self) -> None:
        version = self.index.version
        if version == self._built or time.monotonic() - self._built_at < self.rebuild_gap:
            return
        rows = self._rows()
        digests = self.index.digests("")
        seq = self._seq + 1
        current: dict[str, SessionSummary] = {}
        moved = False
        for row in rows:
            current[row.id] = row
            fingerprint = self._fingerprint(row, digests)
            known = self._entries.get(row.id)
            if known is None or known[1] != fingerprint:
                self._entries[row.id] = seq, fingerprint
                self._removed.pop(row.id, None)
                moved = True
        for gone in [i for i in self._entries if i not in current]:
            del self._entries[gone]
            self._removed[gone] = seq
            moved = True
        if len(self._removed) > MAX_TOMBSTONES:
            oldest = sorted(self._removed.items(), key=lambda item: item[1])
            for gone, at in oldest[: len(self._removed) - MAX_TOMBSTONES]:
                del self._removed[gone]
                self._floor = max(self._floor, at)
        if moved:
            self._seq = seq
        self._current = current
        self._built = version
        self._built_at = time.monotonic()

    # -- answering -------------------------------------------------------------------------

    def cursor(self) -> str:
        return f"{self._boot}.{self._seq}"

    def _answer(self, since: str) -> Answer:
        boot, _, number = since.partition(".")
        try:
            seen = int(number)
        except ValueError:
            seen = -1
        cursor = self.cursor()
        if boot != self._boot or seen < self._floor or seen > self._seq:
            return Answer(cursor, reset=True, changed=list(self._current.values()))
        changed = [self._current[i] for i, (at, _) in self._entries.items() if at > seen]
        removed = sorted(i for i, at in self._removed.items() if at > seen)
        return Answer(cursor, changed=changed, removed=removed)

    def poll(self, since: str, wait: float = 0.0) -> Answer:
        """Changes since ``since``; waits up to ``wait`` seconds while there are none."""
        deadline = time.monotonic() + max(0.0, min(wait, self.max_wait))
        while True:
            with self._lock:
                self._refresh()
                answer = self._answer(since)
                built = self._built
            remaining = deadline - time.monotonic()
            if not answer.empty or remaining <= 0:
                return answer
            if self.index.version != built:
                time.sleep(min(self.rebuild_gap, remaining))  # fold in after the gap
            else:
                self.index.wait_for_change(built, remaining)

    def priced(self, answer: Answer) -> list[SessionSummary]:
        """The changed rows as sent: each with its price, on a copy."""
        out = []
        for row in answer.changed:
            price = None if row.device else self._price(row)
            out.append(row.model_copy(update={"cost_estimate": price}) if price else row)
        return out
