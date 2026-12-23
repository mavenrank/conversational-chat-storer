"""Session, message and usage models.

Two levels of detail are exposed deliberately:

``SessionSummary`` is what the list view needs and must be cheap to produce —
adapters build it without parsing full transcripts. ``SessionDetail`` adds the
messages and is only built when a session is opened.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, computed_field

from ccsweb.models.blocks import Block
from ccsweb.util.time import UTCDateTime

SourceId = Literal["claude", "gemini", "opencode", "kilocode", "codex"]

Role = Literal["user", "assistant", "system", "info", "error"]


class Usage(BaseModel):
    """Token accounting for one message or a whole session.

    Fields are optional because no single tool reports all of them: Gemini gives
    the full breakdown including ``cached`` and ``thoughts``, opencode reports
    input/output/reasoning, Claude Code reports cache reads and writes
    separately.
    """

    #: Uncached input; cached input is counted separately in cached_tokens.
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_1h_tokens: int = 0
    thinking_tokens: int = 0
    tool_tokens: int = 0
    cost_usd: float | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_tokens(self) -> int:
        """Every token in one request.

        Correct for a *single* message — it reproduces the figure the provider
        itself reports. Do not sum it across a session: each request re-sends the
        whole conversation, so the context gets counted once per turn. Use
        :attr:`generated_tokens` or ``cost_usd`` for aggregates.
        """
        return (
            self.input_tokens
            + self.output_tokens
            + self.cached_tokens
            + self.cache_write_tokens
            + self.cache_write_1h_tokens
            + self.thinking_tokens
            + self.tool_tokens
        )

    @property
    def generated_tokens(self) -> int:
        """Tokens the model actually produced.

        Safe to sum: output and reasoning are new on every turn, never resent.
        """
        return self.output_tokens + self.thinking_tokens

    @property
    def context_tokens(self) -> int:
        """Tokens fed back in as context.

        Grows roughly quadratically over a conversation because each turn
        resends everything before it. Meaningful per request, misleading as a
        sum, so it is reported separately and never folded into a headline
        "tokens used" figure.
        """
        return (
            self.input_tokens
            + self.cached_tokens
            + self.cache_write_tokens
            + self.cache_write_1h_tokens
        )

    def __add__(self, other: Usage) -> Usage:
        cost: float | None
        if self.cost_usd is None and other.cost_usd is None:
            cost = None
        else:
            cost = (self.cost_usd or 0.0) + (other.cost_usd or 0.0)
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cache_write_1h_tokens=self.cache_write_1h_tokens + other.cache_write_1h_tokens,
            thinking_tokens=self.thinking_tokens + other.thinking_tokens,
            tool_tokens=self.tool_tokens + other.tool_tokens,
            cost_usd=cost,
        )


class Message(BaseModel):
    """One turn in a conversation."""

    id: str
    role: Role
    blocks: list[Block] = Field(default_factory=list)

    started_at: UTCDateTime | None = None
    completed_at: UTCDateTime | None = None

    model: str | None = None
    provider: str | None = None
    usage: Usage | None = None

    #: Identifies the API response this turn came from. Several turns can share
    #: one — Claude Code splits a response across records and repeats the usage
    #: object — so totals must be summed once per request, not per message.
    request_id: str | None = None

    #: True when this turn belongs to a subagent rather than the main thread.
    is_sidechain: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def duration_ms(self) -> int | None:
        """How long the model took to produce this turn."""
        if self.started_at is None or self.completed_at is None:
            return None
        delta = (self.completed_at - self.started_at).total_seconds() * 1000
        return int(delta) if delta >= 0 else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def text(self) -> str:
        """Concatenated prose, used for search and previews."""
        return "\n".join(b.text for b in self.blocks if b.kind == "text")


class ProjectRef(BaseModel):
    """The workspace a session belonged to."""

    #: Stable identifier, source-specific (a path hash for Gemini/Claude, a row
    #: id for opencode).
    id: str
    name: str = ""
    path: str = ""


class CostEstimate(BaseModel):
    """Current standard API equivalent, kept separate from source-recorded cost."""

    estimated_usd: float | None = None
    priced_requests: int = 0
    unpriced_requests: int = 0
    unpriced_models: list[str] = Field(default_factory=list)
    missing_usage_tokens: int = 0
    calculated_at: str | None = None
    is_stale: bool = False
    complete: bool = False
    rates_verified_at: str = ""
    #: Models a subscription includes that the API does not sell (Codex's
    #: approval reviewer). Their requests are neither priced nor missing.
    included_models: list[str] = Field(default_factory=list)
    #: Priced from the chat's token totals at one model's base rate, because
    #: the tool kept no per-request usage (or another machine sent only totals).
    approximate: bool = False
    #: The tool recorded no token usage for this chat, so there is nothing to price.
    no_usage: bool = False


class Activity(BaseModel):
    """What a chat is doing now, for status dots (see ccsweb/activity.py)."""

    state: Literal[
        "working", "waiting_on_you", "waiting_background", "delegated", "idle", "settled"
    ]
    #: What it waits on: questions, background tasks, agents.
    waiting_on: list[str] = Field(default_factory=list)
    children_running: int = 0


class SessionSummary(BaseModel):
    """List-view metadata. Must be cheap for adapters to produce."""

    id: str
    source: SourceId
    title: str = ""
    project: ProjectRef | None = None
    cwd: str = ""

    created_at: UTCDateTime | None = None
    updated_at: UTCDateTime | None = None

    #: Native source archives remain readable alongside current conversations.
    is_archived: bool = False
    #: Fast native indexes may omit counts until a transcript is opened.
    counts_exact: bool = True

    #: Inferred from recorded lifecycle events, never from file modification alone.
    run_status: Literal["running", "idle", "unknown"] = "unknown"
    status_updated_at: UTCDateTime | None = None

    #: Every turn, user + assistant. Useful, but a poor headline: agents emit
    #: dozens of turns per human instruction.
    message_count: int = 0
    #: Turns the human actually typed. This is what the UI leads with.
    user_message_count: int = 0
    models: list[str] = Field(default_factory=list)
    #: Provider/gateway ids the session used (opencode's ``providerID``).
    #: Required for pricing: the same model costs different amounts on
    #: OpenCode Go versus Zen, so the model id alone cannot price a session.
    providers: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    cost_estimate: CostEstimate | None = None

    #: Set when this session is itself a subagent run. Such sessions are hidden
    #: from the default list and surfaced inline under their parent instead.
    is_subagent: bool = False
    is_approval_review: bool = False
    parent_session_id: str | None = None
    subagent_count: int = 0
    approval_review_count: int = 0

    #: Alternate transcripts of the same conversation. Claude Code writes a new
    #: file on every resume/fork, each containing the whole prior history, so one
    #: conversation can appear as a dozen near-identical sessions. Only the
    #: longest is listed; the rest hang off it here.
    is_fork: bool = False
    fork_of: str | None = None
    fork_count: int = 0

    #: The app that started the chat, exactly as the tool records it: Claude
    #: Code's ``entrypoint`` (``t3-code``, ``claude-desktop``, ``cli``,
    #: ``sdk-cli``) or Codex's ``originator`` (``T3 Code``, ``Codex Desktop``,
    #: ``codex-tui``, ``codex_exec``). Empty when the tool does not say.
    client: str = ""
    #: Started by a script or another program (``claude -p``, the Agent SDK,
    #: ``codex exec``, an app driving Codex) rather than typed in a chat app.
    is_automated: bool = False
    #: For automated chats, what ran it: ``Cadence comparison``, ``claude -p``.
    automation: str = ""
    #: The tool no longer has this chat; it is served from CCS's own archive.
    from_archive: bool = False

    #: Where the data came from on disk, shown in the UI and used for debugging.
    source_path: str = ""
    #: The machine that recorded it; ``None`` means this one.
    device: str | None = None
    #: Filled in for listings from the run status and T3 Code's state.
    activity: Activity | None = None
    #: How the last turn ended when it did not finish normally: the plan's
    #: ``usage_limit``, an API ``error``, ``interrupted`` by the person, or
    #: ``stopped`` (cancelled, usually by the agent that started it).
    ending: Literal["", "usage_limit", "error", "interrupted", "stopped"] = ""
    #: Another agent started this chat (a T3 Code delegate or native subagent).
    started_by_agent: bool = False
    #: The other transcripts of the same T3 Code thread: it switched provider
    #: (Claude to Codex, say) and each provider kept its own transcript.
    thread_chats: list[str] = Field(default_factory=list)


class SessionDetail(SessionSummary):
    """Full transcript."""

    messages: list[Message] = Field(default_factory=list)

    #: Subagent runs spawned by this session, resolved from the tool calls.
    subagents: list[SessionSummary] = Field(default_factory=list)
    approval_reviews: list[SessionSummary] = Field(default_factory=list)

    #: Earlier/alternate transcripts of this same conversation.
    forks: list[SessionSummary] = Field(default_factory=list)
