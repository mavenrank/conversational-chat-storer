"""What each chat is doing now: working, waiting on you, waiting on others, idle.

The run status every source reports says whether a chat's last turn is still
open. T3 Code knows more for the chats it runs: questions and approvals
waiting for the person, background tasks not yet collected, delegated agents
still working, and whether the thread was settled. Other machines' chats get
only the run status.

"No activity for 10 minutes" (stalled) depends on the clock, so the browser
works it out from ``updated_at``.
"""

from __future__ import annotations

from collections import Counter

from ccsweb.models import Activity, SessionSummary
from ccsweb.sources.t3state import T3Snapshot


def annotate(rows: list[SessionSummary], snapshot: T3Snapshot) -> list[SessionSummary]:
    """Copies of the rows with ``activity`` set; index rows are shared, so never mutated."""
    running_children: Counter[str] = Counter()
    for child in snapshot.children.values():
        if child.status in ("running", "pending", "starting"):
            running_children[child.parent] += 1
    out = []
    for row in rows:
        update: dict = {}
        if activity := _activity(row, snapshot, running_children):
            update["activity"] = activity
        thread = None if row.device else snapshot.threads.get(snapshot.by_chat.get(row.id, ""))
        if thread is not None:
            ending = _ending(row.ending, thread.last_run)
            if ending != row.ending:
                update["ending"] = ending
            if thread.id in snapshot.children or thread.relationship == "subagent":
                update["started_by_agent"] = True
            if len(thread.chats) > 1:
                update["thread_chats"] = [c for c in thread.chats if c != row.id]
        out.append(row.model_copy(update=update) if update else row)
    return out


def _ending(transcript: str, last_run: str) -> str:
    """T3 Code knows how its last run ended; the transcript knows why it failed."""
    if last_run == "cancelled":
        return "stopped"
    if last_run == "interrupted":
        return "interrupted"
    if last_run == "failed":
        return transcript if transcript in ("usage_limit", "error") else "error"
    if last_run == "completed":
        return "usage_limit" if transcript == "usage_limit" else ""
    return transcript


def _activity(
    row: SessionSummary, snapshot: T3Snapshot, running_children: Counter[str]
) -> Activity | None:
    thread_id = None if row.device else snapshot.by_chat.get(row.id)
    thread = snapshot.threads.get(thread_id or "")
    if thread is None:
        if row.run_status == "running":
            return Activity(state="working")
        return None
    children = running_children.get(thread.id, 0)
    if thread.pending_requests:
        return Activity(
            state="waiting_on_you",
            waiting_on=[f"{thread.pending_requests} open question or approval"],
        )
    if thread.running or row.run_status == "running":
        return Activity(state="working", children_running=children)
    if children:
        return Activity(
            state="delegated",
            children_running=children,
            waiting_on=[f"{children} agent{'s' if children != 1 else ''}"],
        )
    if thread.background:
        return Activity(state="waiting_background", waiting_on=thread.background[:5])
    return Activity(state="settled" if thread.settled else "idle")
