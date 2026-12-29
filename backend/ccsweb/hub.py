"""Two hubs that catch each other up.

Each hub (Fjora and friday-mba) keeps its own archive and pulls the machines
it can reach. When both are awake, each pulls the other's archive so either
one holds everything. Only reads cross the wire: a hub serves its archive on
``GET /api/hub/archive`` and one chat on ``GET /api/hub/archive/<id>``.

Rules:

* **Identity is origin plus chat id.** A hub's own chats are ``source:id``
  locally; on the other hub they become ``@<origin>/source:id``. Chats a hub
  got from a third machine already carry that machine's ``@<device>/`` prefix
  and keep it, so the same chat never lands under two ids.
* **No echo.** A hub never takes back its own chats from the other hub.
* **Add, or replace with newer; never delete.** An entry is copied when it is
  missing or the other hub's copy is newer (later update, then more messages).
* **Private chats never travel.** The serving hub leaves them out and the
  receiving hub checks again.
* **Paced like a backup**: one chat at a time with a pause between.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ccsweb import quiet
from ccsweb.archive import Archive
from ccsweb.models import SessionDetail, SessionSummary
from ccsweb.peers import PEER_PREFIX, Peer, PeerUnavailable, peer_id

logger = logging.getLogger(__name__)


def canonical(chat_id: str, origin: str) -> str:
    """The chat's id as any other machine names it."""
    return chat_id if chat_id.startswith(PEER_PREFIX) else peer_id(origin, chat_id)


def device_of(chat_id: str, origin: str) -> str:
    if chat_id.startswith(PEER_PREFIX):
        return chat_id[1:].partition("/")[0]
    return origin


def localize(session, origin: str):
    """Rewrite a summary or transcript from ``origin`` to canonical ids."""
    device = device_of(session.id, origin)
    session.id = canonical(session.id, origin)
    session.device = device
    if session.parent_session_id:
        session.parent_session_id = canonical(session.parent_session_id, origin)
    if session.fork_of:
        session.fork_of = canonical(session.fork_of, origin)
    if isinstance(session, SessionDetail):
        for message in session.messages:
            for block in message.blocks:
                detail = getattr(block, "detail", None)
                child = getattr(detail, "child_session_id", None)
                if child:
                    detail.child_session_id = canonical(child, origin)
        for group in (session.subagents, session.approval_reviews, session.forks):
            for child in group:
                localize(child, origin)
    return session


def _newer(incoming: SessionSummary, existing: SessionSummary | None) -> bool:
    if existing is None:
        return True
    a = (incoming.updated_at or incoming.created_at, incoming.message_count)
    b = (existing.updated_at or existing.created_at, existing.message_count)
    if a[0] is None or b[0] is None:
        return a[1] > b[1]
    return a > b


class HubSync:
    """Pull the other hub's archive into ours, now and every ``interval`` seconds."""

    interval = 600.0
    pause = 1.0

    def __init__(
        self,
        archive: Archive,
        own_name: str,
        hubs: Callable[[], list[Peer]],
        public: Callable[[list[SessionSummary]], list[SessionSummary]],
        ready: threading.Event,
    ) -> None:
        self.archive = archive
        self.own_name = own_name
        self.hubs = hubs
        self.public = public
        self.ready = ready
        self._stop = threading.Event()
        self.last_run: dict | None = None
        self.on_done: Callable[[int], None] | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="ccs-hub-sync", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        self.ready.wait()
        while not self._stop.is_set():
            if not quiet.wait_until_idle(self._stop, "catching up from other hubs"):
                return
            for hub in self.hubs():
                try:
                    with quiet.heavy:
                        self.sync(hub)
                except Exception:  # noqa: BLE001 - try again next round
                    logger.exception("Catching up from %s failed", hub.name)
            self._stop.wait(self.interval)

    def sync(self, hub: Peer) -> int:
        """Copy what ``hub`` has that we lack or hold older; returns chats copied."""
        if not hub.enabled or hub.suppressed():
            return 0
        try:
            listing = hub.archive_listing()
        except PeerUnavailable:
            return 0
        origin = listing.get("device") or hub.name
        rows: list[SessionSummary] = []
        for entry in listing.get("entries", []):
            raw = entry.get("summary")
            if not raw:
                continue
            try:
                summary = localize(SessionSummary.model_validate(raw), origin)
            except ValueError:
                continue
            if summary.device == self.own_name:
                continue  # our own chat coming back: never
            rows.append(summary)
        wanted = {s.id for s in self.public(rows)}
        known = self.archive.summaries()
        copied = 0
        started = _now()
        for summary in rows:
            if self._stop.is_set():
                break
            if summary.id not in wanted or not _newer(summary, known.get(summary.id)):
                continue
            remote_id = _remote_id(summary.id, origin)
            try:
                detail = hub.archived_session(remote_id)
            except PeerUnavailable:
                break  # it went to sleep; pick up next round
            if detail is None:
                continue
            detail = localize(detail, origin)
            if detail.id != summary.id or not self.public([detail]):
                continue
            self.archive.store(detail, summary, save=False)
            copied += 1
            if copied % 50 == 0:
                self.archive.save_index()
            self._stop.wait(self.pause)
        if copied:
            self.archive.save_index()
            logger.info("Caught up %d chats from %s", copied, hub.name)
        self.last_run = {
            "hub": hub.name,
            "started_at": started,
            "finished_at": _now(),
            "copied": copied,
        }
        if copied and self.on_done:
            self.on_done(copied)
        return copied


def _remote_id(chat_id: str, origin: str) -> str:
    """How the serving hub names a chat: its own chats carry no prefix there."""
    prefix = f"{PEER_PREFIX}{origin}/"
    return chat_id.removeprefix(prefix) if chat_id.startswith(prefix) else chat_id


def snapshot_manifest(
    archive: Archive,
    folder: Path,
    every_days: int = 7,
    keep: int = 12,
    public: Callable[[list[SessionSummary]], list[SessionSummary]] | None = None,
) -> Path | None:
    """A dated copy of ``archive/index.json`` once a week, outside anything hubs write.

    ``public`` filters out private chats, whose entries the copy leaves out.
    """
    source = archive.index_path
    if not source.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    copies = sorted(folder.glob("index-*.json"))
    if copies:
        try:
            last = datetime.strptime(copies[-1].stem.removeprefix("index-"), "%Y-%m-%d").replace(
                tzinfo=UTC
            )
        except ValueError:
            last = None
        if last and datetime.now(UTC) - last < timedelta(days=every_days):
            return None
    target = folder / f"index-{datetime.now(UTC):%Y-%m-%d}.json"
    raw = json.loads(source.read_text(encoding="utf-8"))
    entries = raw.get("entries", {}) if isinstance(raw, dict) else {}
    if public is not None and isinstance(entries, dict):
        rows = []
        for entry in entries.values():
            try:
                rows.append(SessionSummary.model_validate(entry.get("summary")))
            except (ValueError, AttributeError):
                continue
        keep_ids = {row.id for row in public(rows)}
        raw["entries"] = {cid: e for cid, e in entries.items() if cid in keep_ids}
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(raw), encoding="utf-8")
    temp.replace(target)
    for old in sorted(folder.glob("index-*.json"))[:-keep]:
        old.unlink(missing_ok=True)
    return target


def _now() -> str:
    return datetime.now(UTC).isoformat()
