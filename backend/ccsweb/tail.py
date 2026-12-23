"""What changed at the end of a chat since the browser last heard.

The chat view loads pages of turns once. While a chat is on screen, the
browser keeps a tail stream open (``/api/sessions/{id}/tail``); each time the
chat's file changes, the server reparses it and sends only the turns whose
content changed, with the messages they cover that changed, so a running
agent's new steps appear without refetching pages.

Turns only change at the end of a chat, so only the last few are compared.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from ccsweb.lazy import elide_session
from ccsweb.models import Message, SessionDetail
from ccsweb.turns import Turn

#: Turns before the newest that may still change (a status flips when the next
#: prompt arrives).
_LOOKBACK = 2


def _digest(text: str) -> str:
    return hashlib.blake2b(text.encode(), digest_size=12).hexdigest()


@dataclass
class TailState:
    turns: dict[int, str] = field(default_factory=dict)
    messages: dict[int, str] = field(default_factory=dict)
    total: int | None = None


def diff(
    state: TailState, session: SessionDetail, turns: list[Turn], threshold: int
) -> dict | None:
    """The changed tail as an event payload, or ``None`` when nothing changed."""
    total = len(turns)
    if state.total is None:
        floor = max(0, total - _LOOKBACK)
    else:
        floor = max(0, min(state.total, total) - _LOOKBACK)
    changed: list[Turn] = []
    for turn in turns[floor:]:
        digest = _digest(turn.model_dump_json())
        if state.turns.get(turn.index) != digest:
            state.turns[turn.index] = digest
            changed.append(turn)
    if not changed and state.total == total:
        return None
    state.total = total

    fresh: dict[int, Message] = {}
    for turn in changed:
        for index in range(turn.first, min(turn.last, len(session.messages) - 1) + 1):
            message = session.messages[index]
            digest = _digest(message.model_dump_json())
            if state.messages.get(index) != digest:
                state.messages[index] = digest
                fresh[index] = message
    if fresh:
        view = SessionDetail.model_construct(
            **{**session.__dict__, "messages": [m.model_copy(deep=True) for m in fresh.values()]}
        )
        elide_session(view, threshold)
        fresh = dict(zip(fresh, view.messages, strict=True))
    return {
        "total": total,
        "turns": [turn.model_dump(mode="json") for turn in changed],
        "messages": {str(i): m.model_dump(mode="json") for i, m in fresh.items()},
    }
