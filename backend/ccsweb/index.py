"""The session index: every chat's summary, kept current in the background.

Requests never scan chat stores. The indexer refreshes each source when its
files change (and on a slow sweep, because "running" expires with time), stores
the summaries in SQLite so the next start is instant, and bumps a version that
``/api/events`` pushes to the browser, which then refetches only what changed.

Rows are grouped in scopes: ``("", source)`` for this machine's sources and
``(device, "*")`` for another machine. Replacing a scope upserts changed rows
and drops rows that disappeared. An offline machine's scope is simply not
replaced, so its chats stay listed while it sleeps.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ccsweb import quiet
from ccsweb.models import SessionSummary
from ccsweb.peers import NoSyncFeed

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1


class SessionIndex:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._rows: dict[str, tuple[tuple[str, str], str, SessionSummary]] = {}
        self._version = 0
        self._changes: deque[tuple[int, list[str]]] = deque(maxlen=64)
        self._known: set[tuple[str, str]] = set()
        self._db: sqlite3.Connection | None = None
        #: Notified on every version bump, for requests that wait for a change.
        self._bumped = threading.Condition(self._lock)
        self._open()

    # Persistence -----------------------------------------------------------

    def _open(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                db.execute("DROP TABLE IF EXISTS sessions")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            db.execute(
                "CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, device TEXT NOT NULL,"
                " scope TEXT NOT NULL, digest TEXT NOT NULL, data TEXT NOT NULL)"
            )
            for sid, device, scope, digest, data in db.execute(
                "SELECT id, device, scope, digest, data FROM sessions"
            ):
                try:
                    summary = SessionSummary.model_validate_json(data)
                except ValueError:
                    continue
                self._rows[sid] = (device, scope), digest, summary
                self._known.add((device, scope))
            self._db = db
        except sqlite3.Error:
            logger.warning("Session index unavailable; running from memory", exc_info=True)
            self._db = None

    # Reads -----------------------------------------------------------------

    @property
    def version(self) -> int:
        return self._version

    def sessions(self) -> list[SessionSummary]:
        """All indexed summaries. Callers must not mutate them."""
        with self._lock:
            return [row[2] for row in self._rows.values()]

    def rows(self, scope: tuple[str, str]) -> list[SessionSummary]:
        """The summaries in one scope. Callers must not mutate them."""
        with self._lock:
            return [row[2] for row in self._rows.values() if row[0] == scope]

    def get(self, session_id: str) -> SessionSummary | None:
        with self._lock:
            row = self._rows.get(session_id)
            return row[2] if row else None

    def digests(self, device: str = "") -> dict[str, str]:
        """Each row's content digest for one machine's rows ("" is this one)."""
        with self._lock:
            return {sid: row[1] for sid, row in self._rows.items() if row[0][0] == device}

    def wait_for_change(self, version: int, timeout: float) -> int:
        """Block until the version moves past ``version`` or ``timeout`` passes."""
        with self._bumped:
            self._bumped.wait_for(lambda: self._version != version, timeout=max(0.0, timeout))
            return self._version

    def changes_since(self, version: int) -> list[str] | None:
        """Ids changed after ``version``; ``None`` when too old to know."""
        with self._lock:
            if version >= self._version:
                return []
            if not self._changes or self._changes[0][0] > version + 1:
                return None
            return sorted({i for v, ids in self._changes if v > version for i in ids})

    def is_known(self, scope: tuple[str, str]) -> bool:
        """Whether ``scope`` has been read, in this run or a saved one."""
        return scope in self._known

    def mark_known(self, scope: tuple[str, str]) -> None:
        self._known.add(scope)

    def count(self, device: str = "") -> int:
        with self._lock:
            return sum(
                1
                for (dev, _), _, s in self._rows.values()
                if dev == device and not (s.is_subagent or s.is_approval_review or s.is_fork)
            )

    # Writes ----------------------------------------------------------------

    def replace(self, scope: tuple[str, str], sessions: Iterable[SessionSummary]) -> list[str]:
        """Make ``scope`` hold exactly ``sessions``; returns the ids that changed."""
        incoming = {}
        for session in sessions:
            data = session.model_dump_json()
            incoming[session.id] = (
                hashlib.blake2b(data.encode(), digest_size=12).hexdigest(),
                data,
                session,
            )
        with self._lock:
            current = {sid for sid, row in self._rows.items() if row[0] == scope}
            removed = current - incoming.keys()
            changed = [
                sid
                for sid, (digest, _, _) in incoming.items()
                if sid not in self._rows or self._rows[sid][1] != digest
            ]
            for sid in removed:
                del self._rows[sid]
            for sid in changed:
                digest, _, summary = incoming[sid]
                self._rows[sid] = scope, digest, summary
            self._known.add(scope)
            ids = changed + sorted(removed)
            if ids:
                self._version += 1
                self._changes.append((self._version, ids))
                self._persist(scope, [incoming[s] for s in changed], removed)
                self._bumped.notify_all()
            return ids

    def touch(self) -> None:
        """Announce a change that is not a row change (costs, devices)."""
        with self._lock:
            self._version += 1
            self._changes.append((self._version, []))
            self._bumped.notify_all()

    def _persist(self, scope, rows, removed) -> None:
        if self._db is None:
            return
        device, name = scope
        try:
            self._db.execute("BEGIN")
            self._db.executemany(
                "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?)",
                [(s.id, device, name, digest, data) for digest, data, s in rows],
            )
            self._db.executemany("DELETE FROM sessions WHERE id=?", [(i,) for i in removed])
            self._db.execute("COMMIT")
        except sqlite3.Error:
            logger.warning("Could not save the session index", exc_info=True)
            try:
                self._db.execute("ROLLBACK")
            except sqlite3.Error:
                pass


class Indexer:
    """Keeps a :class:`SessionIndex` current from local sources and other machines."""

    #: Changes inside one source are coalesced at most this often (an agent writes
    #: its chat every second or two; the listing need not follow each write)...
    min_interval = 5.0
    #: ...and a source whose scan is slow waits this many times its scan time, so
    #: rescanning a busy source never takes more than a tenth of the time.
    cost_factor = 10.0
    #: Time alone changes state ("running" expires) and file watching can miss a
    #: change, so every source is checked this often; one whose files did not change
    #: is not read (see :meth:`Registry.refresh_source`).
    sweep_interval = 60.0

    def __init__(self, index: SessionIndex, registry) -> None:
        self.index = index
        self.registry = registry
        self._stop = threading.Event()
        self._dirty: set[str] = set()
        self._wake = threading.Condition()
        self._last: dict[str, float] = {}
        self._cost: dict[str, float] = {}
        self._threads: list[threading.Thread] = []
        #: Set once every local source has been read in this run.
        self.initial_done = threading.Event()
        #: Called with the ids whenever local rows change (prices them, for one).
        self.on_change: Callable[[list[str]], None] | None = None

    # Lifecycle -------------------------------------------------------------

    def start(self) -> None:
        self._spawn(self._initial, "index-initial")
        self._spawn(self._loop, "index-loop")
        self._spawn(self._watch, "index-watch")
        for peer in self.registry.peers:
            self._spawn(lambda peer=peer: self._peer_loop(peer), f"index-peer-{peer.name}")

    def stop(self) -> None:
        self._stop.set()
        with self._wake:
            self._wake.notify_all()

    def _spawn(self, target, name) -> None:
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)

    # Local sources ----------------------------------------------------------

    def refresh(self, source_id: str) -> list[str]:
        started = time.monotonic()
        self._last[source_id] = started
        read_at = getattr(self.registry, "read_at", lambda _source: None)
        read_before = read_at(source_id)
        changed = self.registry.refresh_source(source_id)
        if read_before is None or read_at(source_id) != read_before:
            # Only real reads say what a read costs; an unchanged source is skipped.
            self._cost[source_id] = time.monotonic() - started
        if changed and self.on_change:
            self.on_change(changed)
        return changed

    def refresh_all(self) -> None:
        # Sources are independent and mostly I/O bound; cold scans overlap.
        with ThreadPoolExecutor(max_workers=len(self.registry.adapters) or 1) as pool:
            list(pool.map(self.refresh, list(self.registry.adapters)))

    def mark_dirty(self, source_id: str) -> None:
        with self._wake:
            self._dirty.add(source_id)
            self._wake.notify_all()

    def _initial(self) -> None:
        started = time.monotonic()
        self.refresh_all()
        logger.info("Read every source in %.0f s", time.monotonic() - started)
        self.initial_done.set()
        self.index.touch()

    def _loop(self) -> None:
        next_sweep = time.monotonic() + self.sweep_interval
        while not self._stop.is_set():
            with self._wake:
                self._wake.wait(timeout=1.0)
                due = {
                    s
                    for s in self._dirty
                    if time.monotonic() - self._last.get(s, 0) >= self._gap(s)
                }
                self._dirty -= due
            for source_id in due:
                self.refresh(source_id)
            if time.monotonic() >= next_sweep:
                next_sweep = time.monotonic() + self.sweep_interval
                # One after another: an unchanged source costs a few stat calls.
                for source_id in list(self.registry.adapters):
                    self.refresh(source_id)

    def _gap(self, source_id: str) -> float:
        adapter = self.registry.adapters.get(source_id)
        return max(
            self.min_interval,
            self._cost.get(source_id, 0.0) * self.cost_factor,
            getattr(adapter, "min_gap", 0.0),
        )

    def _watch(self) -> None:
        try:
            from watchfiles import watch
        except ImportError:
            return  # the sweep still keeps the index current
        roots = {
            source_id: [p for p in adapter.watch_paths() if p.exists()]
            for source_id, adapter in self.registry.adapters.items()
        }
        paths = sorted({str(p) for ps in roots.values() for p in ps})
        if not paths:
            return
        try:
            for changes in watch(
                *paths,
                stop_event=self._stop,
                debounce=800,
                rust_timeout=5000,
                yield_on_timeout=False,
            ):
                for _, changed in changes:
                    for source_id, ps in roots.items():
                        if any(changed.startswith(str(p)) for p in ps) and self.registry.adapters[
                            source_id
                        ].is_relevant(Path(changed)):
                            self.mark_dirty(source_id)
        except Exception:  # noqa: BLE001 - watching is an optimization over the sweep
            logger.warning("File watching stopped; relying on the periodic sweep", exc_info=True)

    # Other machines ---------------------------------------------------------

    def refresh_peer(self, peer) -> list[str]:
        was_online = peer.status().online
        sessions = peer.fetch()
        if sessions is not None:
            # Older peers still list fleet chats; never take them in.
            sessions = self.registry.public(sessions)
        changed = [] if sessions is None else self.index.replace((peer.name, "*"), sessions)
        if changed and self.on_change:
            self.on_change(changed)
        if not changed and peer.status().online != was_online:
            self.index.touch()  # the devices list shows who is online
        return changed

    #: How long the other machine holds a "nothing changed yet" request open.
    long_poll_seconds = 240.0
    #: After a batch of changes, wait this long so a busy chat sends one batch a minute.
    min_sync_gap = 60.0
    #: Backoff bounds for unreachable machines and for older ones polled whole.
    poll_floor = 60.0
    poll_ceiling = 600.0

    def _peer_loop(self, peer) -> None:
        """Keep one machine's rows current, asking only for what changed.

        Machines with ``/api/sync/sessions`` are long-polled: the request waits
        over there until something changes, so idle machines trade one small
        request every few minutes. Older machines get their whole listing
        revalidated by ETag, backing off while it stays unchanged. Either way
        nothing is asked while this machine is busy (see :mod:`ccsweb.quiet`).
        """
        handed_over = False
        rows: dict[str, object] = {}
        cursor = ""
        legacy = False
        delay = self.poll_floor
        while not self._stop.is_set():
            if not peer.enabled:
                self._stop.wait(peer.list_ttl_seconds)
                continue
            if peer.suppressed():
                # Its hub has it: show the hub's copies instead of a stale listing.
                if not handed_over:
                    peer.mark_handed_over()
                    self.index.replace((peer.name, "*"), [])
                    handed_over = True
                rows, cursor = {}, ""
                self._stop.wait(peer.list_ttl_seconds)
                continue
            handed_over = False
            if not quiet.wait_until_idle(self._stop, f"syncing with {peer.name}"):
                return
            was_online = peer.status().online
            if legacy:
                changed = self.refresh_peer(peer)
                delay = (
                    max(self.poll_floor, peer.list_ttl_seconds)
                    if changed
                    else min(self.poll_ceiling, delay * 2)
                )
                self._stop.wait(delay)
                continue
            asked = time.monotonic()
            try:
                answer = peer.sync(cursor, self.long_poll_seconds)
            except NoSyncFeed:
                legacy, delay = True, self.poll_floor
                continue
            online = peer.status().online
            if answer is None:
                if online != was_online:
                    self.index.touch()  # the devices list shows who is online
                self._stop.wait(delay)
                delay = min(self.poll_ceiling, delay * 2)
                continue
            delay = self.poll_floor
            if answer.reset:
                rows = {}
            for gone in answer.removed:
                rows.pop(gone, None)
            for session in answer.changed:
                rows[session.id] = session
            cursor = answer.cursor
            if answer.reset or answer.changed or answer.removed:
                listing = list(rows.values())
                peer.note_count(
                    sum(not (s.is_subagent or s.is_approval_review or s.is_fork) for s in listing)
                )
                # Older peers still list fleet chats; never take them in.
                changed = self.index.replace((peer.name, "*"), self.registry.public(listing))
                if changed and self.on_change:
                    self.on_change(changed)
                elif online != was_online:
                    self.index.touch()
                self._stop.wait(self.min_sync_gap)
            else:
                if online != was_online:
                    self.index.touch()
                if time.monotonic() - asked < self.long_poll_seconds / 2:
                    self._stop.wait(self.poll_floor)  # it answered without waiting: don't spin

    def add_peer(self, peer) -> None:
        """Start polling a machine added from the machines page."""
        self.registry.peers.append(peer)
        self._spawn(lambda: self._peer_loop(peer), f"index-peer-{peer.name}")
