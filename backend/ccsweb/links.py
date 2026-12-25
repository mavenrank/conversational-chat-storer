"""Who started whom: a chat's whole family of agents, as a tree.

Two sources of links are merged:

- What the chat tools record themselves, already on every listed chat:
  subagent runs (``parent_session_id``), approval reviews and forks.
- What T3 Code records (``sources/t3state.py``): tasks delegated to other
  agents and models, native subagents it tracked, and forks, mapped from T3
  threads to the chats CCS lists. A T3 thread with no listed chat still
  appears, by its title, so the tree has no holes.

Links are derived on request from data already in memory, so there is no
table to keep in step.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, Field

from ccsweb.models import SessionSummary
from ccsweb.sources.t3state import T3Snapshot

LinkKind = Literal["root", "subagent", "delegate", "review", "fork"]
MAX_NODES = 600


class FamilyNode(BaseModel):
    #: A CCS chat id, or ``t3:<thread>`` for a T3 thread CCS does not list.
    id: str
    parent: str | None = None
    kind: LinkKind = "root"
    title: str = ""
    source: str = ""
    model: str = ""
    status: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    device: str | None = None
    #: The chat is in CCS's history and can be opened.
    listed: bool = False
    t3_thread: str | None = None


class Family(BaseModel):
    root: str
    current: str
    nodes: list[FamilyNode] = Field(default_factory=list)


def _key(thread_id: str, snapshot: T3Snapshot, rows: dict[str, SessionSummary]) -> str:
    thread = snapshot.threads.get(thread_id)
    chats = thread.chats if thread else []
    listed = [chat for chat in chats if chat in rows]
    return (listed or chats or [f"t3:{thread_id}"])[0]


def _graph(
    rows: Iterable[SessionSummary], snapshot: T3Snapshot
) -> tuple[dict[str, SessionSummary], dict[str, tuple[str, LinkKind]], dict[str, str]]:
    """Every chat's parent link, from chat records and T3 Code's lineage."""
    by_id = {row.id: row for row in rows}
    parents: dict[str, tuple[str, LinkKind]] = {}
    t3_of: dict[str, str] = {}

    for row in by_id.values():
        if row.parent_session_id:
            kind: LinkKind = "review" if row.is_approval_review else "subagent"
            parents[row.id] = (row.parent_session_id, kind)
        elif row.fork_of:
            parents[row.id] = (row.fork_of, "fork")

    for thread in snapshot.threads.values():
        key = _key(thread.id, snapshot, by_id)
        child = snapshot.children.get(thread.id)
        # An agent's own subagents are already linked from its transcript;
        # T3 Code's copy of one CCS does not list would only repeat it.
        if child is not None and child.origin == "provider_native" and key not in by_id:
            continue
        t3_of[key] = thread.id
        if not thread.parent or key in parents:
            continue
        kind = (
            "fork"
            if thread.relationship == "fork"
            else "delegate"
            if child is not None and child.origin == "app_owned"
            else "subagent"
        )
        parents[key] = (_key(thread.parent, snapshot, by_id), kind)
    return by_id, parents, t3_of


def _root_of(key: str, parents: dict[str, tuple[str, LinkKind]]) -> str:
    seen = {key}
    while key in parents and parents[key][0] not in seen:
        key = parents[key][0]
        seen.add(key)
    return key


def family(chat_id: str, rows: Iterable[SessionSummary], snapshot: T3Snapshot) -> Family | None:
    by_id, parents, t3_of = _graph(rows, snapshot)
    if chat_id not in by_id and chat_id not in t3_of:
        return None

    root = _root_of(chat_id, parents)

    children: dict[str, list[str]] = {}
    for child, (parent, _kind) in parents.items():
        children.setdefault(parent, []).append(child)

    nodes: list[FamilyNode] = []
    queue = [root]
    visited: set[str] = set()
    while queue and len(nodes) < MAX_NODES:
        key = queue.pop(0)
        if key in visited:
            continue
        visited.add(key)
        nodes.append(_node(key, parents.get(key), by_id, snapshot, t3_of.get(key)))
        kids = children.get(key, [])
        kids.sort(key=lambda k: _started(k, by_id, snapshot, t3_of.get(k)) or "")
        queue.extend(kids)
    return Family(root=root, current=chat_id, nodes=nodes)


def _started(
    key: str, rows: dict[str, SessionSummary], snapshot: T3Snapshot, thread: str | None
) -> str | None:
    row = rows.get(key)
    if row and row.created_at:
        return row.created_at.isoformat()
    t3 = snapshot.threads.get(thread or "")
    return t3.created_at if t3 else None


def _node(
    key: str,
    link: tuple[str, LinkKind] | None,
    rows: dict[str, SessionSummary],
    snapshot: T3Snapshot,
    thread_id: str | None,
) -> FamilyNode:
    row = rows.get(key)
    thread = snapshot.threads.get(thread_id or "")
    child = snapshot.children.get(thread_id or "")
    node = FamilyNode(
        id=key,
        parent=link[0] if link else None,
        kind=link[1] if link else "root",
        listed=row is not None,
        t3_thread=thread_id,
    )
    if row is not None:
        node.title = row.title
        node.source = row.source
        node.model = next((m for m in row.models if not m.startswith("<")), "")
        node.status = row.run_status
        node.started_at = row.created_at.isoformat() if row.created_at else None
        node.ended_at = row.updated_at.isoformat() if row.updated_at else None
        node.device = row.device
    if child is not None:
        node.title = node.title or child.title
        node.model = child.model or node.model
        node.source = node.source or child.provider
        # T3 Code knows whether a delegated run finished better than file times.
        node.status = child.status or node.status
        node.started_at = child.started_at or node.started_at
        node.ended_at = child.completed_at or node.ended_at
    if thread is not None:
        node.title = node.title or thread.title
        node.started_at = node.started_at or thread.created_at
    return node


class AgentRun(BaseModel):
    """A root chat that started other agents, with its whole family summed up."""

    root: FamilyNode
    agents: int = 0
    by_kind: dict[str, int] = Field(default_factory=dict)
    running: int = 0
    #: Tools and models across the family, with counts.
    sources: dict[str, int] = Field(default_factory=dict)
    models: dict[str, int] = Field(default_factory=dict)
    started_at: str | None = None
    ended_at: str | None = None
    automation: str = ""


def runs(
    rows: Iterable[SessionSummary], snapshot: T3Snapshot, since: str | None = None
) -> list[AgentRun]:
    """Every family with at least one child, newest activity first.

    ``since`` (ISO time) keeps families whose last activity is at or after it.
    """
    by_id, parents, t3_of = _graph(rows, snapshot)
    members: dict[str, list[str]] = {}
    for key in parents:
        members.setdefault(_root_of(key, parents), []).append(key)
    out: list[AgentRun] = []
    for root, keys in members.items():
        nodes = [_node(k, parents.get(k), by_id, snapshot, t3_of.get(k)) for k in keys]
        head = _node(root, None, by_id, snapshot, t3_of.get(root))
        times = [t for n in [head, *nodes] for t in (n.started_at, n.ended_at) if t]
        ended = max(times, default=None)
        if since and (ended is None or ended < since):
            continue
        run = AgentRun(
            root=head,
            agents=len(nodes),
            # A reused T3 thread can predate its parent; the root's start is the run's.
            started_at=head.started_at or min(times, default=None),
            ended_at=ended,
            automation=by_id[root].automation if root in by_id else "",
        )
        for node in [head, *nodes]:
            if node is not head:
                run.by_kind[node.kind] = run.by_kind.get(node.kind, 0) + 1
            if node.status in ("running", "working", "in_progress", "pending"):
                run.running += 1
            if node.source:
                run.sources[node.source] = run.sources.get(node.source, 0) + 1
            if node.model:
                run.models[node.model] = run.models.get(node.model, 0) + 1
        out.append(run)
    out.sort(key=lambda r: r.ended_at or "", reverse=True)
    return out
