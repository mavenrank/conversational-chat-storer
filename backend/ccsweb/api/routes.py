"""HTTP routes.

Endpoints:

``GET  /api/sources``                     configured sources and availability
``GET  /api/sessions``                    merged listing, subagents hidden
``GET  /api/sessions/{id}``               transcript with heavy payloads elided
``GET  /api/sessions/{id}/blocks/{ref}``  one block's full payload (accordions)
``GET  /api/sessions/{id}/markdown``      export
``GET  /api/search``                      full-text over every backed-up chat (fts.py)
``GET  /api/stats``                       totals for the dashboard
``GET  /api/stats/timeseries``            values per day or week, split by one dimension
``GET  /api/stats/overview``              today, 26 weeks of days, busiest projects
``GET  /api/projects``                    one row per project (Delta's, else the folder)
``GET  /api/projects/{id}``               one project and its chats
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, TypeAdapter

from ccsweb import activity, delta, quiet, stats, tail
from ccsweb.archive import ArchiveWorker
from ccsweb.config import device_name, get_settings
from ccsweb.export.markdown import session_to_markdown
from ccsweb.fts import SearchIndex
from ccsweb.hub import HubSync, snapshot_manifest
from ccsweb.index import Indexer
from ccsweb.lazy import elide_session, locate_block
from ccsweb.links import AgentRun, Family, family, runs
from ccsweb.models import Block, Message, SessionDetail, SessionSummary, Usage
from ccsweb.peers import PeerUnavailable
from ccsweb.pricing import catalog as prices
from ccsweb.pricing.service import CostService
from ccsweb.private import Privacy, PrivacyWatch, default_fleet_ids_path
from ccsweb.registry import Registry, SourceStatus
from ccsweb.sources.t3state import T3State
from ccsweb.sync import SyncFeed
from ccsweb.turns import Turn, TurnHeader, build_turns, header, mark_running

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

_registry = Registry.from_settings()
# Prices come from public lists kept under ~/.ccsweb/prices and refreshed daily.
_prices = prices.PriceSync(prices.configure(get_settings().archive_root.parent / "prices"))
_costs = CostService(_registry, cache_path=get_settings().archive_root.parent / "cost-cache.json")
_archive = _registry.archive
_indexer = Indexer(_registry.index, _registry)
_indexer.on_change = lambda _ids: _costs.refresh()
_costs.on_done = _registry.index.touch
_prices.on_change = _costs.reprice_all
# Delta (the user's project manager) says which project each chat's folder is in.
_delta = delta.DeltaLink(get_settings().archive_root.parent / "delta-projects.json")
_delta.on_change = _registry.index.touch
# T3 Code's own record of which thread started which (read-only, see t3state.py).
_t3 = T3State()
# Read once up front: privacy needs it for the first listing, and that first read
# is not a change anyone has to be told about.
_t3.snapshot()
_t3.on_change = _registry.index.touch
# Fleet chats are private: never indexed, listed, served, backed up or searched.
_privacy = Privacy(
    get_settings().archive_root.parent / "private.json", fleet_ids=default_fleet_ids_path()
)
# The indexer asks often; T3 Code's state is re-read for it only when that could
# matter (a chat it has not seen, or every few minutes), see T3State.snapshot_for.
_registry.private = lambda rows: _privacy.private_ids(
    rows, _t3.snapshot_for([r.id for r in rows if not r.device])
)
_registry.privacy_version = lambda: (_privacy.rules(), _t3.privacy_version())
# ...and a chat that turns private (a rule file, or T3 Code moving its thread into
# a fleet project) leaves every answer within seconds, see PrivacyWatch.
_privacy_watch = PrivacyWatch(_privacy, _t3, _registry.index.touch)
_backups = ArchiveWorker(_archive, _registry, _indexer.initial_done)
# Search reads only the backups, so other machines are never asked for anything.
_search = SearchIndex(get_settings().archive_root.parent / "search.sqlite")


# The other hub's archive, pulled into ours while both are awake (see ccsweb.hub).
_hubsync = HubSync(
    _archive,
    device_name(),
    lambda: [p for p in _registry.peers if p.hub],
    _registry.public,
    _indexer.initial_done,
)


# New copies can bring back chats a tool deleted, and the toolbar shows backup state.
def _backed_up(result) -> None:
    if result.added or result.updated:
        _registry.index.touch()
        _search.poke()
    try:
        # A weekly dated copy of the manifest, outside anything the hubs write.
        snapshot_manifest(
            _archive, get_settings().archive_root.parent / "manifests", public=_registry.public
        )
    except OSError:
        logger.warning("Could not copy the archive manifest", exc_info=True)


def _caught_up(_copied: int) -> None:
    _registry.index.touch()
    _search.poke()


_backups.on_done = _backed_up
_hubsync.on_done = _caught_up


def _held_from_search() -> set[str]:
    """Archived chats that are private: search neither indexes nor drops them yet."""
    archived = list(_archive.summaries().values())
    kept = {s.id for s in _registry.public(archived)}
    return {s.id for s in archived if s.id not in kept}


def start_background() -> None:
    """Index, price and back up in the background; requests only read the results."""
    _indexer.start()
    _privacy_watch.start()
    _costs.refresh()
    _backups.start()
    _prices.start()
    _delta.start()
    _hubsync.start()
    _search.start(
        lambda: {e.id: e.content_hash for e in _archive.load_index().values()},
        _archive.load,
        _indexer.initial_done,
        held=_held_from_search,
    )


def stop_background() -> None:
    _privacy_watch.stop()
    _t3.close()
    _indexer.stop()
    _backups.stop()
    _prices.stop()
    _delta.stop()
    _hubsync.stop()
    _search.stop()


# Responses are built once per index version and query, then served as bytes;
# an unchanged listing answers a revalidation with 304 and no body at all.
_SUMMARIES = TypeAdapter(list[SessionSummary])
_responses: OrderedDict[tuple, tuple[int, bytes]] = OrderedDict()
_responses_lock = threading.Lock()
#: Versions restart with the process; the boot id keeps old ETags from matching.
_BOOT = secrets.token_hex(3)


def _versioned(request: Request, key: tuple, build: Callable[[], bytes]) -> Response:
    version = _registry.index.version
    etag = f'W/"{_BOOT}.{version}.{abs(hash(key)) % 10**8}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    with _responses_lock:
        hit = _responses.get(key)
    if hit and hit[0] == version:
        body = hit[1]
    else:
        body = build()
        with _responses_lock:
            _responses[key] = version, body
            _responses.move_to_end(key)
            while len(_responses) > 24:
                _responses.popitem(last=False)
    return Response(body, media_type="application/json", headers=headers)


class SourceOut(BaseModel):
    id: str
    display_name: str
    available: bool
    root: str
    session_count: int
    error: str | None = None

    @classmethod
    def of(cls, status: SourceStatus) -> SourceOut:
        return cls(**status.__dict__)


class StatsOut(BaseModel):
    """Aggregate counters.

    Tokens are reported as a breakdown rather than one sum on purpose. Agent
    loops resend the whole conversation on every request, so summing per-request
    ``input`` (and cache reads) across a session counts the same context dozens
    of times — a 3-task kilocode dataset totalled 4.5M that way, against 70k
    actually generated. ``output_tokens`` is the only figure that reflects text
    the models really produced, so the UI leads with it.
    """

    session_count: int
    message_count: int
    message_count_is_complete: bool

    input_tokens: int
    output_tokens: int
    cached_tokens: int
    thinking_tokens: int
    #: Sum of every category. Kept for completeness; not a headline figure.
    cumulative_tokens: int

    total_cost_usd: float
    by_source: dict[str, int]
    by_model: dict[str, int]


@router.get("/sources", response_model=list[SourceOut])
def list_sources() -> list[SourceOut]:
    return [SourceOut.of(s) for s in _registry.statuses()]


@router.get("/sessions", response_model=list[SessionSummary])
def list_sessions(
    request: Request,
    source: list[str] | None = Query(default=None),
    include_subagents: bool = Query(default=False),
    include_approval_reviews: bool = Query(default=False),
    include_forks: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=20000),
    offset: int = Query(default=0, ge=0),
    with_costs: bool = Query(default=False),
    local_only: bool = Query(default=False),
) -> Response:
    """``local_only`` and ``with_costs`` serve another machine indexing this one."""

    def build() -> bytes:
        sessions = _registry.list_sessions(
            sources=source,
            include_subagents=include_subagents,
            include_approval_reviews=include_approval_reviews,
            include_forks=include_forks,
            include_peers=not local_only,
        )[offset : offset + limit]
        if not local_only:
            sessions = activity.annotate(sessions, _t3.snapshot())
        if with_costs:
            # Index rows are shared; priced copies are made for this response only.
            sessions = [
                s if s.device else s.model_copy(update={"cost_estimate": _costs.session(s)})
                for s in sessions
            ]
        return _SUMMARIES.dump_json(sessions)

    key = (
        "sessions",
        tuple(source or ()),
        include_subagents,
        include_approval_reviews,
        include_forks,
        limit,
        offset,
        with_costs,
        local_only,
    )
    return _versioned(request, key, build)


# Other machines ask this feed for changes since their cursor (see ccsweb.sync).
_feed = SyncFeed(
    _registry.index,
    lambda: _registry.list_sessions(
        include_subagents=True,
        include_approval_reviews=True,
        include_forks=True,
        include_peers=False,
    ),
    _costs.session,
)


class SyncOut(BaseModel):
    cursor: str
    reset: bool
    changed: list[SessionSummary]
    removed: list[str]


@router.get("/sync/sessions", response_model=SyncOut)
def sync_sessions(
    since: str = Query(default="", max_length=64),
    wait: float = Query(default=0, ge=0, le=300),
) -> Response:
    """This machine's own chats that changed since ``since``, for another machine.

    Waits up to ``wait`` seconds while nothing has changed, so an idle pair of
    machines trades one small request every few minutes instead of whole listings.
    """
    answer = _feed.poll(since, wait)
    body = SyncOut(
        cursor=answer.cursor,
        reset=answer.reset,
        changed=_feed.priced(answer),
        removed=answer.removed,
    ).model_dump_json()
    return Response(body, media_type="application/json", headers={"Cache-Control": "no-store"})


def _remote(request: Request) -> bool:
    host = request.client.host if request.client else None
    return host not in ("127.0.0.1", "::1", "localhost", "testclient")


def _not_while_busy(request: Request) -> None:
    """Another machine's backup can wait while this one is in use (a game, a build)."""
    if _remote(request):
        reason = quiet.busy()
        if reason:
            raise HTTPException(
                status_code=503, detail=f"busy: {reason}", headers={"Retry-After": "600"}
            )


def _local_only(request: Request) -> None:
    """Delta's project list can name private folders; it never leaves this machine."""
    host = request.client.host if request.client else None
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="only available on this machine")


@router.get("/delta")
def delta_matches(request: Request) -> Response:
    """Delta projects and which project each listed chat belongs to, for badges."""
    _local_only(request)
    return _versioned(
        request,
        ("delta",),
        lambda: json.dumps(delta.matches(_delta, _registry.list_sessions())).encode(),
    )


@router.get("/activity/by-project")
def activity_by_project(request: Request) -> Response:
    """Chats per Delta project, read by Delta itself (see ccsweb/delta.py)."""
    _local_only(request)

    def build() -> bytes:
        body = delta.activity(_delta, _registry.list_sessions(), get_settings().ui_url)
        body["generated"] = datetime.now(UTC).isoformat()
        return json.dumps(body).encode()

    return _versioned(request, ("activity-by-project",), build)


@router.get("/activity/by-folder")
def activity_by_folder(
    request: Request,
    machine: str | None = Query(default=None),
    path: str | None = Query(default=None),
) -> Response:
    """Chats per working folder; ``machine`` and ``path`` (a folder prefix) narrow it."""
    _local_only(request)

    def build() -> bytes:
        rows = delta.activity_by_folder(_delta, _registry.list_sessions(), get_settings().ui_url)
        if machine:
            rows = [r for r in rows if r["machine"] == machine.lower()]
        if path:
            prefix = delta.normalise(path)
            rows = [r for r in rows if r["norm"] == prefix or r["norm"].startswith(prefix + "/")]
        return json.dumps({"generated": datetime.now(UTC).isoformat(), "folders": rows}).encode()

    return _versioned(request, ("activity-by-folder", machine, path), build)


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    """Server-sent events: one ``index`` event whenever anything listed changes.

    The browser refetches only what an event names, so nothing polls. The first
    event after (re)connecting carries ``changed: null``, meaning "refetch all".
    """

    async def stream():
        seen: int | None = None
        last_sent = monotonic()
        t3_checked = 0.0
        yield "retry: 3000\n\n"
        while not await request.is_disconnected():
            # T3 Code's state is re-read every 5 s; a change bumps the index.
            if monotonic() - t3_checked >= 5:
                t3_checked = monotonic()
                await asyncio.to_thread(_t3.snapshot)
            index = _registry.index
            version = index.version
            if version != seen:
                changed = None if seen is None else index.changes_since(seen)
                payload = {
                    "version": version,
                    "changed": changed,
                    "indexing": not _indexer.initial_done.is_set(),
                }
                yield f"event: index\ndata: {json.dumps(payload)}\n\n"
                seen, last_sent = version, monotonic()
            elif monotonic() - last_sent >= 15:
                yield ": keep-alive\n\n"
                last_sent = monotonic()
            # Reading the version is a field access, so checking often costs nothing
            # and a change reaches the browser within a tenth of a second.
            await asyncio.sleep(0.1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class DeviceOut(BaseModel):
    name: str
    url: str | None = None
    local: bool = False
    online: bool = True
    session_count: int = 0
    last_seen: str | None = None
    error: str | None = None
    #: ``ccsweb`` version; peers report it on their listings (older ones do not).
    version: str | None = None
    poll_seconds: float | None = None
    enabled: bool = True
    #: A token is set for this peer. The token itself is never sent.
    has_token: bool = False
    #: Chats per tool, from the index.
    sources: dict[str, int] = {}
    last_chat_at: str | None = None
    #: How many of its chats this machine holds a backup of.
    archived: int = 0
    running: int = 0


def _device_rows() -> dict[str | None, list[SessionSummary]]:
    rows: dict[str | None, list[SessionSummary]] = {}
    for summary in activity.annotate(_registry.list_sessions(), _t3.snapshot()):
        rows.setdefault(summary.device, []).append(summary)
    return rows


def _device_out(base: DeviceOut, rows: list[SessionSummary], archived: set[str]) -> DeviceOut:
    sources: dict[str, int] = {}
    for summary in rows:
        sources[summary.source] = sources.get(summary.source, 0) + 1
    latest = max((s.updated_at for s in rows if s.updated_at), default=None)
    return base.model_copy(
        update={
            # From the index, so an offline machine still shows its last-known chats.
            "session_count": len(rows),
            "sources": sources,
            "last_chat_at": latest.isoformat() if latest else None,
            "archived": sum(s.id in archived for s in rows),
            "running": sum(bool(s.activity and s.activity.state == "working") for s in rows),
        }
    )


def _devices() -> list[DeviceOut]:
    from ccsweb.api.app import _version

    rows = _device_rows()
    archived = set(_archive.load_index())
    local = DeviceOut(
        name=device_name(),
        local=True,
        session_count=len(rows.get(None, [])),
        version=_version(),
        last_seen=datetime.now(UTC).isoformat(),
    )
    out = [_device_out(local, rows.get(None, []), archived)]
    for peer in _registry.peers:
        status = peer.status()
        base = DeviceOut(
            **vars(status),
            poll_seconds=peer.list_ttl_seconds,
            enabled=peer.enabled,
            has_token=bool(peer.token),
        )
        out.append(_device_out(base, rows.get(peer.name, []), archived))
    return out


@router.get("/devices", response_model=list[DeviceOut])
def list_devices() -> list[DeviceOut]:
    return _devices()


class DeviceEdit(BaseModel):
    url: str | None = None
    poll_seconds: float | None = None
    enabled: bool | None = None
    #: Write-only: set to change it, ``""`` to remove it, leave out to keep it.
    token: str | None = None


def _peers_path() -> Path:
    return get_settings().archive_root.parent / "peers.json"


@router.put("/devices/{name}", response_model=list[DeviceOut])
def put_device(request: Request, name: str, edit: DeviceEdit) -> list[DeviceOut]:
    """Add or change another machine in ``peers.json``. Only this machine may call it.

    The poll interval is the user's to choose per machine (a fragile laptop
    is polled rarely); nothing here changes it unless the request does.
    """
    from ccsweb.peers import MAX_POLL_SECONDS, MIN_POLL_SECONDS, Peer, save_peer

    _local_only(request)
    if name.casefold() == device_name().casefold():
        raise HTTPException(status_code=422, detail="this machine is not a peer")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
        raise HTTPException(status_code=422, detail="names use letters, digits, . _ and -")
    if edit.url is not None and not re.fullmatch(r"https?://[^\s/]+(:\d+)?/?", edit.url):
        raise HTTPException(status_code=422, detail="url must look like http://host:8787")
    if edit.poll_seconds is not None and not (
        MIN_POLL_SECONDS <= edit.poll_seconds <= MAX_POLL_SECONDS
    ):
        raise HTTPException(
            status_code=422,
            detail=f"poll every {MIN_POLL_SECONDS} to {MAX_POLL_SECONDS} seconds",
        )
    changes = edit.model_dump()
    try:
        save_peer(_peers_path(), name, changes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    peer = next((p for p in _registry.peers if p.name == name), None)
    if peer is None:
        peer = Peer(name, edit.url or "", edit.token or "")
        peer.configure(poll_seconds=edit.poll_seconds, enabled=edit.enabled)
        _indexer.add_peer(peer)
    else:
        peer.configure(**changes)
    _registry.index.touch()
    return _devices()


@router.get("/sessions/{session_id:path}/blocks/{ref}", response_model=Block)
def get_block(session_id: str, ref: str) -> Block:
    """Full payload for one block — backs the lazy accordions."""
    session = _registry.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    block = locate_block(session, ref)
    if block is None:
        raise HTTPException(status_code=404, detail="block not found")
    return block


# Parsed chats and their turns, so paging a long chat slices instead of reparsing
# (the largest chat takes over a second to parse). Keyed by the index row, which
# changes whenever the chat does.
_parsed: OrderedDict[str, tuple[tuple, SessionDetail, list[Turn]]] = OrderedDict()
_parsed_lock = threading.Lock()


def _parsed_chat(session_id: str) -> tuple[SessionDetail, list[Turn], tuple]:
    row = _registry.index.get(session_id)
    stamp = (
        (row.updated_at, row.message_count, row.run_status, row.usage.output_tokens)
        if row
        else None
    )
    with _parsed_lock:
        hit = _parsed.get(session_id)
        if hit and stamp is not None and hit[0] == stamp:
            _parsed.move_to_end(session_id)
            return hit[1], hit[2], stamp
    try:
        session = _registry.get_session(session_id)
    except PeerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    turns = build_turns(session)
    mark_running(turns, session.run_status == "running")
    stamp = stamp or (session.updated_at, len(session.messages))
    with _parsed_lock:
        _parsed[session_id] = stamp, session, turns
        _parsed.move_to_end(session_id)
        while len(_parsed) > 8:
            _parsed.popitem(last=False)
    return session, turns, stamp


class OutlineOut(BaseModel):
    id: str
    version: str
    #: The chat's header data: the detail without its messages.
    session: SessionDetail
    turns: list[TurnHeader]


class TurnPageOut(BaseModel):
    version: str
    total: int
    start: int
    turns: list[Turn]
    #: The messages these turns cover, by index, with heavy payloads elided.
    messages: dict[int, Message]


def _version_of(stamp: tuple) -> str:
    return hashlib.sha1(repr(stamp).encode()).hexdigest()[:12]


def _etagged(request: Request, etag: str, build: Callable[[], BaseModel]) -> Response:
    """A JSON body with a strong ETag, or 304 when the browser already has it."""
    tag = f'"{etag}"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(build().model_dump_json(), media_type="application/json", headers=headers)


@router.get("/sessions/{session_id:path}/outline", response_model=OutlineOut)
def get_outline(request: Request, session_id: str) -> Response:
    """The chat's header and every turn's header: prompt, counts, duration, status."""
    session, turns, stamp = _parsed_chat(session_id)
    meta = session.model_copy(update={"messages": []})
    meta.cost_estimate = _costs.session(session)
    meta = activity.annotate([meta], _t3.snapshot())[0]
    body = OutlineOut(
        id=session_id, version=_version_of(stamp), session=meta, turns=[header(t) for t in turns]
    ).model_dump_json()
    # Hashing the body also catches changes outside the transcript, like a new price.
    tag = f'"o.{hashlib.sha1(body.encode()).hexdigest()[:16]}"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@router.get("/sessions/{session_id:path}/turns", response_model=TurnPageOut)
def get_turns(
    request: Request,
    session_id: str,
    start: int | None = Query(default=None, ge=0),
    end: int | None = Query(default=None, ge=0),
    last: int | None = Query(default=None, ge=1, le=200),
) -> TurnPageOut:
    """A page of turns: ``start``..``end`` (exclusive), or the ``last`` N."""
    session, turns, stamp = _parsed_chat(session_id)
    total = len(turns)
    if last is not None:
        first = max(0, total - last)
        stop = total
    else:
        first = min(start or 0, total)
        stop = min(end if end is not None else first + 16, total, first + 200)
    version = _version_of(stamp)
    return _etagged(
        request,
        f"t.{version}.{first}.{stop}",
        lambda: _turn_page(session, turns, first, stop, version),
    )


def _turn_page(
    session: SessionDetail, turns: list[Turn], first: int, stop: int, version: str
) -> TurnPageOut:
    page = turns[first:stop]
    covered: dict[int, Message] = {}
    for turn in page:
        for index in range(turn.first, turn.last + 1):
            covered[index] = session.messages[index]
    view = SessionDetail.model_construct(
        **{**session.__dict__, "messages": [m.model_copy(deep=True) for m in covered.values()]}
    )
    elide_session(view, get_settings().elide_threshold_bytes)
    return TurnPageOut(
        version=version,
        total=len(turns),
        start=first,
        turns=page,
        messages=dict(zip(covered, view.messages, strict=True)),
    )


def _tail_payload(session_id: str, state: tail.TailState) -> dict | None:
    session = _registry.get_session(session_id, use_archive=False)
    if session is None:
        return None
    turns = build_turns(session)
    mark_running(turns, session.run_status == "running")
    return tail.diff(state, session, turns, get_settings().elide_threshold_bytes)


@router.get("/sessions/{session_id:path}/tail")
async def tail_chat(request: Request, session_id: str) -> Response:
    """Server-sent ``turns`` events while a chat on this machine changes.

    The browser opens this only for the chat on screen. The chat's file is
    checked every tenth of a second; 250 ms after it changes (at most once a
    second), the chat is reparsed and the changed turns and messages are sent
    (see tail.py). Parsing only the appended lines would make this cheaper for
    very long chats; it is not done yet.
    Chats from other machines have no tail: their peers are polled as usual.
    """
    row = _registry.index.get(session_id)
    if row is None or row.device or not row.source_path:
        return Response(status_code=204)
    path = Path(row.source_path)

    def stamp() -> tuple[int, int] | None:
        try:
            info = path.stat()
        except OSError:
            return None
        return info.st_mtime_ns, info.st_size

    async def stream():
        yield "retry: 3000\n\n"
        state = tail.TailState()
        seen = stamp()
        due: float | None = monotonic() - 1  # send the current tail first
        parsed_at = 0.0
        last_sent = monotonic()
        while not await request.is_disconnected():
            now = monotonic()
            current = stamp()
            if current != seen:
                # Settle for 250 ms, and reparse at most once a second: a long
                # chat takes about half a second to parse.
                seen, due = current, max(now + 0.25, parsed_at + 1.0)
            if due is not None and now >= due:
                due, parsed_at = None, now
                try:
                    payload = await asyncio.to_thread(_tail_payload, session_id, state)
                except Exception:  # noqa: BLE001 - a bad parse must not end the stream
                    payload = None
                if payload:
                    yield f"event: turns\ndata: {json.dumps(payload)}\n\n"
                    last_sent = now
            if now - last_sent >= 15:
                yield ": keep-alive\n\n"
                last_sent = now
            await asyncio.sleep(0.1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


_RUNS = TypeAdapter(list[AgentRun])


@router.get("/agents")
def list_agent_runs(request: Request, days: int = Query(default=30, ge=1, le=3650)) -> Response:
    """Families of agents (a root chat and everything it started), newest first.

    Automated chats (Cadence, ``claude -p``) are summed per automation so the
    agents page can show each as a lane.
    """

    def build() -> bytes:
        from datetime import timedelta

        since = datetime.now(UTC) - timedelta(days=days)
        rows = _registry.list_sessions(
            include_subagents=True, include_approval_reviews=True, include_forks=True
        )
        found = runs(rows, _t3.snapshot(), since=since.isoformat())
        automations: dict[str, dict] = {}
        for row in rows:
            if not row.is_automated or row.is_subagent:
                continue
            when = row.updated_at or row.created_at
            if when is not None and when.tzinfo is None:
                when = when.replace(tzinfo=UTC)  # older rows store naive UTC
            if when is None or when < since:
                continue
            name = row.automation or "Automated"
            entry = automations.setdefault(
                name, {"name": name, "chats": 0, "last_at": None, "sources": {}, "recent": []}
            )
            entry["chats"] += 1
            stamp = when.isoformat()
            if entry["last_at"] is None or stamp > entry["last_at"]:
                entry["last_at"] = stamp
            entry["sources"][row.source] = entry["sources"].get(row.source, 0) + 1
            entry["recent"].append(
                {"id": row.id, "title": row.title, "at": stamp, "source": row.source}
            )
        for entry in automations.values():
            entry["recent"] = sorted(entry["recent"], key=lambda r: r["at"], reverse=True)[:8]
        return b'{"days":%d,"runs":%s,"automations":%s}' % (
            days,
            _RUNS.dump_json(found),
            json.dumps(
                sorted(automations.values(), key=lambda a: a["last_at"] or "", reverse=True)
            ).encode(),
        )

    return _versioned(request, ("agents", days, datetime.now(UTC).date()), build)


@router.get("/sessions/{session_id:path}/family", response_model=Family)
def get_family(request: Request, session_id: str) -> Response:
    """The chat's whole family of agents: the root it descends from and every run below it."""
    rows = _registry.list_sessions(
        include_subagents=True, include_approval_reviews=True, include_forks=True
    )
    found = family(session_id, rows, _t3.snapshot())
    if found is None:
        raise HTTPException(status_code=404, detail="session not found")
    body = found.model_dump_json()
    tag = f'"f.{hashlib.sha1(body.encode()).hexdigest()[:16]}"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@router.get("/sessions/{session_id:path}/markdown", response_class=PlainTextResponse)
def get_markdown(session_id: str) -> str:
    session = _registry.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return session_to_markdown(session)


@router.get("/sessions/{session_id:path}", response_model=SessionDetail)
def get_session(
    request: Request, session_id: str, full: bool = Query(default=False)
) -> SessionDetail:
    if full:
        _not_while_busy(request)
    try:
        session = _registry.get_session(session_id)
    except PeerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    session.cost_estimate = _costs.session(session)
    if full:
        return session
    return elide_session(session, get_settings().elide_threshold_bytes)


class SearchTurnHit(BaseModel):
    turn: int
    #: ``prompt``, ``answer`` or ``work`` (commands, paths, agent tasks).
    part: str
    #: Text around the match; matches sit between \x02 and \x03.
    snippet: str


class SearchResult(BaseModel):
    session: SessionSummary
    hits: list[SearchTurnHit]
    #: The title matched too.
    in_title: bool = False


class SearchOut(BaseModel):
    query: str
    #: The index has covered every backup at least once.
    ready: bool
    progress: tuple[int, int]
    results: list[SearchResult]
    #: Chats with more hits than were returned.
    truncated: bool = False


class SearchStatusOut(BaseModel):
    ready: bool
    progress: tuple[int, int]
    size_bytes: int


@router.get("/search/status", response_model=SearchStatusOut)
def search_status() -> SearchStatusOut:
    """How far the search index has got, and its size on disk."""
    return SearchStatusOut(
        ready=_search.ready, progress=_search.progress, size_bytes=_search.size_bytes()
    )


@router.get("/search", response_model=SearchOut)
def search(
    q: str = Query(min_length=2, max_length=200),
    source: list[str] | None = Query(default=None),
    device: str | None = Query(default=None, description="a machine name, or 'local'"),
    chat: str | None = Query(default=None, description="only this chat (find in chat)"),
    since: str | None = Query(default=None, description="ISO date; chats active since"),
    limit: int = Query(default=40, ge=1, le=200),
    include_reviews: bool = Query(default=False, description="Codex approval reviews too"),
) -> SearchOut:
    """Chats matching ``q``, best first, each with the turns that matched."""
    rows = {
        s.id: s
        for s in _registry.list_sessions(
            include_subagents=True, include_approval_reviews=True, include_forks=True
        )
    }
    for summary in _registry.public(_archive.summaries().values()):
        rows.setdefault(summary.id, summary)

    def keep(summary: SessionSummary) -> bool:
        # Reviews quote the chat they review, so they would echo every match.
        if summary.is_approval_review and not include_reviews and summary.id != chat:
            return False
        if source and summary.source not in source:
            return False
        if device and (summary.device or "local") != device:
            return False
        if since:
            stamp = summary.updated_at or summary.created_at
            if stamp is None or stamp.isoformat()[:10] < since[:10]:
                return False
        return True

    needle = q.strip().casefold()
    # Find in chat wants every matching turn; the search page wants a few per chat.
    per_chat = 500 if chat else 6
    results: dict[str, SearchResult] = {}
    truncated = False
    for hit in _search.search(q, chat=chat, limit=1000 if chat else 3000):
        summary = rows.get(hit.chat)
        if summary is None or not keep(summary):
            continue
        result = results.get(hit.chat)
        if result is None:
            if len(results) >= limit:
                truncated = True
                continue
            result = results[hit.chat] = SearchResult(
                session=summary, hits=[], in_title=needle in summary.title.casefold()
            )
        if len(result.hits) < per_chat:
            result.hits.append(SearchTurnHit(turn=hit.turn, part=hit.part, snippet=hit.snippet))
        else:
            truncated = True
    # Titles: the only match possible for two letters, and a strong one otherwise.
    titled: list[SearchResult] = []
    if not chat:
        for summary in rows.values():
            if summary.id not in results and needle in summary.title.casefold() and keep(summary):
                titled.append(SearchResult(session=summary, hits=[], in_title=True))
        titled.sort(key=lambda r: _stamp(r.session), reverse=True)
    # Every hit is the literal text, so recency orders them better than rank:
    # title and text first, then text, then titles alone; newest first in each.
    found = sorted(results.values(), key=lambda r: _stamp(r.session), reverse=True)
    for result in found:
        result.hits.sort(key=lambda h: h.turn)
    ordered = [r for r in found if r.in_title] + [r for r in found if not r.in_title] + titled
    if len(ordered) > limit:
        truncated = True
    return SearchOut(
        query=q,
        ready=_search.ready,
        progress=_search.progress,
        results=ordered[:limit],
        truncated=truncated,
    )


def _stamp(summary: SessionSummary) -> float:
    stamp = summary.updated_at or summary.created_at
    if stamp is None:
        return 0.0
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.timestamp()


@router.get("/stats", response_model=StatsOut)
def get_stats(request: Request) -> Response:
    return _versioned(request, ("stats",), lambda: _stats().model_dump_json().encode())


def _stats() -> StatsOut:
    # Session *count* is of real conversations, so subagents stay excluded.
    sessions = _registry.list_sessions()
    # Usage must include them: a subagent run costs real money, and omitting it
    # understated opencode by 1.36M output tokens and $1.92 on the reference
    # store (3.53M/$79.34 shown against 4.89M/$81.26 actually spent).
    billable = _registry.list_sessions(include_subagents=True, include_approval_reviews=True)
    by_source: dict[str, int] = {}
    by_model: dict[str, int] = {}
    totals = Usage()
    cost = 0.0
    messages = 0

    for session in sessions:
        by_source[session.source] = by_source.get(session.source, 0) + 1
        for model in session.models:
            by_model[model] = by_model.get(model, 0) + 1
        messages += session.message_count

    for session in billable:
        totals = totals + session.usage
        cost += session.usage.cost_usd or 0.0

    return StatsOut(
        session_count=len(sessions),
        message_count=messages,
        message_count_is_complete=all(s.counts_exact for s in sessions),
        input_tokens=totals.input_tokens,
        output_tokens=totals.output_tokens,
        cached_tokens=totals.cached_tokens,
        thinking_tokens=totals.thinking_tokens,
        cumulative_tokens=totals.total_tokens,
        total_cost_usd=round(cost, 4),
        by_source=by_source,
        by_model=dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:20]),
    )


def _stat_rows() -> stats.Rows:
    return stats.Rows(
        chats=activity.annotate(_registry.list_sessions(), _t3.snapshot()),
        billable=_registry.list_sessions(include_subagents=True, include_approval_reviews=True),
        link=_delta,
        local=device_name(),
        cost_of=stats.cost_from(_costs.session),
    )


_TZ = Query(default=0, ge=-840, le=840, description="the browser's UTC offset in minutes")


@router.get("/stats/timeseries")
def stats_timeseries(
    request: Request,
    bucket: stats.Bucket = Query(default="day"),
    by: stats.By = Query(default="none"),
    metric: stats.Metric = Query(default="chats"),
    days: int = Query(default=30, ge=1, le=730),
    project: str | None = Query(default=None),
    device: str | None = Query(default=None),
    tz: int = _TZ,
) -> Response:
    """Chats, prompts, output tokens or cost over time; see ccsweb/stats.py."""
    if by == "project" or project:
        _local_only(request)  # project names come from Delta, which stays local
    key = ("timeseries", bucket, by, metric, days, project, device, tz, datetime.now(UTC).date())
    return _versioned(
        request,
        key,
        lambda: json.dumps(
            stats.timeseries(
                _stat_rows(),
                bucket=bucket,
                by=by,
                metric=metric,
                days=days,
                project=project,
                device=device,
                tz_minutes=tz,
            )
        ).encode(),
    )


@router.get("/stats/overview")
def stats_overview(request: Request, tz: int = _TZ) -> Response:
    _local_only(request)

    def build() -> bytes:
        body = stats.overview(_stat_rows(), tz_minutes=tz)
        body["generated"] = datetime.now(UTC).isoformat()
        return json.dumps(body).encode()

    return _versioned(request, ("overview", tz, datetime.now(UTC).date()), build)


@router.get("/projects")
def list_projects(request: Request, tz: int = _TZ) -> Response:
    _local_only(request)

    def build() -> bytes:
        rows = stats.projects(_stat_rows(), tz_minutes=tz, delta_projects=_delta.projects())
        return json.dumps(
            {"delta": _delta.available, "origin": _delta.origin, "projects": rows}
        ).encode()

    return _versioned(request, ("projects", tz, datetime.now(UTC).date()), build)


@router.get("/projects/{project_id:path}")
def get_project(
    request: Request,
    project_id: str,
    tz: int = _TZ,
    limit: int = Query(default=400, ge=1, le=5000),
) -> Response:
    """One project's totals and its chats, newest first."""
    _local_only(request)

    def build() -> bytes:
        rows = _stat_rows()
        found = next(
            (
                p
                for p in stats.projects(rows, tz_minutes=tz, delta_projects=_delta.projects())
                if p["id"] == project_id
            ),
            None,
        )
        if found is None:
            raise HTTPException(status_code=404, detail="no chats in this project")
        chats = [
            s
            for s in rows.chats
            if (p := stats.project_of(rows.link, s)) is not None and p.id == project_id
        ][:limit]
        return b'{"project":%s,"chats":%s}' % (
            json.dumps(found).encode(),
            _SUMMARIES.dump_json(chats),
        )

    return _versioned(request, ("project", project_id, tz, limit, datetime.now(UTC).date()), build)


# --------------------------------------------------------------------------- #
# Archive
# --------------------------------------------------------------------------- #


@router.get("/costs")
def costs() -> dict:
    """Source-recorded amounts and current API estimates, calculated off the hot path."""
    return _costs.snapshot()


def _ledger_path():
    return get_settings().archive_root.parent / "subscriptions.json"


def _spend_report() -> dict:
    from datetime import date

    from ccsweb import spend

    sessions = _registry.list_sessions(include_subagents=True, include_approval_reviews=True)
    priced = []
    for session in sessions:
        usd = session.usage.cost_usd
        if usd is None:
            estimate = _costs.session(session)
            usd = estimate.estimated_usd if estimate else None
        priced.append((session, usd))
    return spend.report(spend.load(_ledger_path()), priced, date.today())


@router.get("/spend")
def get_spend() -> dict:
    """Subscriptions paid next to the API-equivalent value of the same usage."""
    return _spend_report()


@router.put("/spend/subscriptions")
def put_subscriptions(subscriptions: list[dict]) -> dict:
    from ccsweb import spend

    try:
        parsed = [spend.Subscription.model_validate(s) for s in subscriptions]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    spend.save(_ledger_path(), parsed)
    return _spend_report()


@router.post("/costs/refresh")
def refresh_costs() -> dict:
    """Re-read local usage immediately; concurrent refresh requests share one worker."""
    return _costs.snapshot(force=True)


class ArchiveStatsOut(BaseModel):
    session_count: int
    by_source: dict[str, int]
    root: str
    size_bytes: int
    #: The latest run's counts and times, background or manual.
    last_run: dict | None = None
    #: Chats the source tools no longer have; history shows them from here.
    only_in_archive: int = 0


@router.get("/archive", response_model=ArchiveStatsOut)
def archive_stats() -> ArchiveStatsOut:
    rescued = sum(
        s.from_archive
        for s in _registry.list_sessions(
            include_subagents=True, include_approval_reviews=True, include_forks=True
        )
    )
    return ArchiveStatsOut(**_archive.stats(), only_in_archive=rescued)


@router.get("/hub/archive")
def hub_archive(request: Request) -> Response:
    """This hub's archive manifest for the other hub: ids, hashes and listing rows.

    Private chats are left out. Read-only, like everything other machines see.
    """
    try:
        info = _archive.index_path.stat()
        stamp = f"{info.st_mtime_ns}.{info.st_size}"
    except OSError:
        stamp = "none"
    etag = f'W/"hub.{_BOOT}.{stamp}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    entries = _archive.load_index()
    keep = {s.id for s in _registry.public(_archive.summaries().values())}
    body = {
        "device": device_name(),
        "entries": [
            {"id": e.id, "content_hash": e.content_hash, "summary": e.summary}
            for e in entries.values()
            if e.id in keep and e.summary
        ],
    }
    return Response(json.dumps(body), media_type="application/json", headers={"ETag": etag})


@router.get("/hub/archive/{session_id:path}")
def hub_archived_session(request: Request, session_id: str) -> Response:
    """One archived chat for the other hub, exactly as stored here."""
    _not_while_busy(request)
    if _registry.is_private(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    detail = _archive.load(session_id)
    if detail is None or not _registry.public([detail]):
        raise HTTPException(status_code=404, detail="session not found")
    return Response(detail.model_dump_json(), media_type="application/json")


@router.post("/archive/run", response_model=ArchiveStatsOut)
def archive_run() -> ArchiveStatsOut:
    """Back up changed chats now, in the background. Unchanged chats are skipped.

    Backups also run on their own every few minutes; this only starts one early.
    The response is the current state; ``last_run`` updates when it finishes.
    """
    threading.Thread(target=_backups.run, name="ccs-archive-now", daemon=True).start()
    return archive_stats()
