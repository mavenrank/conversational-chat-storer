import { memo, useMemo, useState } from "react";
import { ArrowUp, Bot, ChevronRight, Columns2, Link2, Repeat2, ScissorsLineDashed, Terminal } from "lucide-react";
import type { Block, Message, Turn, TurnStep } from "@/lib/types";
import { describeStep, foldSteps, formatSeconds, workSummary, type Folded } from "@/lib/steps";
import { formatCost, formatTokens, formatWhen } from "@/lib/format";
import { modelLabel, modelList, modelSource, realModels } from "@/lib/models";
import { cn } from "@/lib/utils";
import { SourceIcon } from "../SourceIcon";
import { CopyButton } from "../CopyButton";
import { Markdown } from "../Markdown";
import { useLazyBlock } from "../BlockView";
import { StepFace, StepRow } from "./StepRow";

type OpenChild = (id: string, title: string) => void;

export function blockAt(messages: Record<string, Message>, ref: string): Block | undefined {
  const [m, b] = ref.split(".");
  return b === undefined ? undefined : messages[m]?.blocks[Number(b)];
}

const THREAD_CHIP = /\[Thread: [^;\]]+; ref=[^\]]+\]\s*/g;

/** The prompt as typed, without the context chips T3 Code puts in front of it. */
function promptText(turn: Turn, messages: Record<string, Message>): string {
  const message = turn.prompt_ref != null ? messages[turn.prompt_ref] : undefined;
  const text = message?.text ?? turn.prompt;
  if (turn.prompt_kind === "agent") return text.includes("]") ? text.slice(text.indexOf("]") + 1).trim() : text;
  if (turn.prompt_kind === "command") return turn.prompt;
  return text.replace(THREAD_CHIP, "").trim();
}

function agentSender(turn: Turn, messages: Record<string, Message>): string {
  const message = turn.prompt_ref != null ? messages[turn.prompt_ref] : undefined;
  const match = message?.text.match(/^\[T3 Code: the agent in T3 thread [^\s(]+ \(([^)]+)\)/);
  return match?.[1] ?? "another agent";
}

export const TurnView = memo(function TurnView({
  turn,
  messages,
  sessionId,
  onOpenSubagent,
  switchedFrom,
}: {
  turn: Turn;
  messages: Record<string, Message>;
  sessionId: string;
  onOpenSubagent?: OpenChild;
  /** The model the turn before used, when this turn moved to another one. */
  switchedFrom?: string;
}) {
  const answer = turn.answer
    .map((ref) => blockAt(messages, ref))
    .filter((b): b is Extract<Block, { kind: "text" }> => b?.kind === "text");
  const answerText = answer.map((b) => b.text).join("\n\n");

  return (
    <article className="group/turn turn" data-turn={turn.index}>
      {turn.compacted_before && <CompactedDivider />}
      {switchedFrom && realModels(turn.models)[0] && <ModelSwitch from={switchedFrom} to={realModels(turn.models)[0]} />}
      {turn.prompt_kind !== "none" && <Prompt turn={turn} messages={messages} />}
      <Work turn={turn} messages={messages} sessionId={sessionId} onOpenSubagent={onOpenSubagent} />
      {answer.length > 0 && (
        <div className="prose-body mt-2 min-w-0">
          {answer.map((block, i) => (
            <Markdown key={i} text={block.text} />
          ))}
        </div>
      )}
      <Footer turn={turn} answer={answerText} sessionId={sessionId} />
    </article>
  );
});

function CompactedDivider() {
  return (
    <div className="my-6 flex items-center gap-3 text-[0.6875rem] text-muted-foreground" role="separator">
      <span className="h-px flex-1 bg-border" />
      <ScissorsLineDashed size={12} />
      Context compacted
      <span className="h-px flex-1 bg-border" />
    </div>
  );
}

/** Where the chat moved to another model, the way T3 Code marks a switch. */
function ModelSwitch({ from, to }: { from: string; to: string }) {
  const source = modelSource(to);
  return (
    <div
      className="mb-1 mt-5 flex items-center gap-2 text-[0.6875rem] text-muted-foreground"
      role="separator"
      title={`${from} → ${to}`}
    >
      <span className="h-px flex-1 bg-border/70" />
      <Repeat2 size={12} />
      {source && <SourceIcon source={source} className="h-3 w-3" />}
      Switched to {modelLabel(to)}
      <span className="h-px flex-1 bg-border/70" />
    </div>
  );
}

function Prompt({ turn, messages }: { turn: Turn; messages: Record<string, Message> }) {
  const text = promptText(turn, messages);
  const [all, setAll] = useState(false);
  const long = text.split("\n").length > 12 || text.length > 1400;
  return (
    <div className="group/prompt mb-2 flex flex-col items-end gap-1.5 pt-4">
      {turn.prompt_kind === "agent" && (
        <span className="inline-flex items-center gap-1 text-[0.6875rem] text-muted-foreground">
          <Bot size={12} /> From {agentSender(turn, messages)}
        </span>
      )}
      {turn.context.length > 0 && (
        <div className="flex max-w-[80%] flex-wrap justify-end gap-1">
          {turn.context.map((chip) => (
            <span
              key={chip.ref}
              className="inline-flex max-w-full items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[0.6875rem] text-muted-foreground"
              title={chip.ref}
            >
              <Link2 size={11} className="shrink-0" />
              <span className="truncate">{chip.title}</span>
            </span>
          ))}
        </div>
      )}
      <div className="flex max-w-[80%] items-start gap-1">
        <CopyButton
          value={text}
          title="Copy prompt"
          className="mt-1 opacity-0 transition-opacity group-hover/prompt:opacity-100"
        />
        <div className="min-w-0 rounded-[0.625rem] bg-user-surface px-3 py-2 text-[0.8125rem] leading-relaxed">
          {turn.prompt_kind === "command" ? (
            <span className="inline-flex items-center gap-1.5 font-mono text-[0.8125rem]">
              <Terminal size={13} className="text-muted-foreground" />
              {text}
            </span>
          ) : (
            <div className={cn("whitespace-pre-wrap break-words", !all && long && "line-clamp-12")}>
              {text}
            </div>
          )}
          {long && turn.prompt_kind !== "command" && (
            <button
              type="button"
              onClick={() => setAll(!all)}
              className="mt-1 text-xs text-muted-foreground hover:text-foreground"
            >
              {all ? "Show less" : "Show all"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

type Entry = { step: TurnStep; block: Block | undefined };

function Work({
  turn,
  messages,
  sessionId,
  onOpenSubagent,
}: {
  turn: Turn;
  messages: Record<string, Message>;
  sessionId: string;
  onOpenSubagent?: OpenChild;
}) {
  const running = turn.status === "running";
  const [open, setOpen] = useState(running);
  const [limit, setLimit] = useState(40);
  const summary = workSummary(turn.counts, turn.duration_ms, turn.status);

  const folded = useMemo(() => {
    if (!open) return [];
    const entries = turn.steps
      .map((step) => {
        const block = blockAt(messages, step.ref);
        return { item: { step, block } as Entry, line: describeStep(step, block) };
      })
      .filter((e) => !e.line.hidden);
    return foldSteps(entries);
  }, [open, turn.steps, messages]);

  const results = useMemo(() => {
    const byTitle = new Map<string, string>();
    for (const step of turn.steps)
      if (step.event === "delegate_finished")
        byTitle.set(step.title.replace(/^Delegated task finished: /, ""), step.text);
    return byTitle;
  }, [turn.steps]);

  if (turn.steps.length === 0) {
    return turn.status === "interrupted" || running ? (
      <p className="py-1 text-xs text-muted-foreground">{summary}</p>
    ) : null;
  }

  return (
    <div className="my-1">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="group/work -ml-1.5 flex items-center gap-1.5 rounded-md px-1.5 py-1 text-[0.8125rem] text-muted-foreground transition-colors hover:bg-accent/50 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronRight
          size={14}
          className={cn("shrink-0 transition-transform duration-150", open && "rotate-90")}
        />
        {running && <span className="ccs-working-dot" aria-hidden />}
        <span className="tabular-nums">{summary || "Worked"}</span>
      </button>
      {open && (
        <div className="animate-slide-up-fade ml-[0.4rem] mt-0.5 border-l border-border/70 pl-2.5">
          {folded.slice(0, limit).map((entry, i) => (
            <FoldedRow
              key={entry.type === "one" ? entry.item.step.ref : `g${i}`}
              entry={entry}
              sessionId={sessionId}
              onOpenSubagent={onOpenSubagent}
              results={results}
            />
          ))}
          {folded.length > limit && (
            <button
              type="button"
              onClick={() => setLimit(limit + 40)}
              className="px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
            >
              Show {Math.min(40, folded.length - limit)} more of {folded.length - limit} steps
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function FoldedRow({
  entry,
  sessionId,
  onOpenSubagent,
  results,
}: {
  entry: Folded<Entry>;
  sessionId: string;
  onOpenSubagent?: OpenChild;
  results: Map<string, string>;
}) {
  const [open, setOpen] = useState(false);
  if (entry.type === "one") {
    const { step, block } = entry.item;
    if (entry.line.icon === "agent" && block?.kind === "tool_use")
      return (
        <DelegationCard
          block={block}
          blockRef={step.ref}
          sessionId={sessionId}
          result={results.get(entry.line.object) ?? ""}
          onOpenSubagent={onOpenSubagent}
        />
      );
    return (
      <StepRow
        step={step}
        block={block}
        line={entry.line}
        sessionId={sessionId}
        onOpenSubagent={onOpenSubagent}
      />
    );
  }
  const errors = entry.items.some((i) => i.line.error);
  return (
    <div>
      <StepFace
        line={{ ...entry.items[0].line, verb: entry.summary, object: "", outcome: "", mono: false, error: errors }}
        open={open}
        expandable
        onToggle={() => setOpen(!open)}
      />
      {open && (
        <div className="ml-3 border-l border-border/50 pl-2">
          {entry.items.map(({ item, line }) => (
            <StepRow
              key={item.step.ref}
              step={item.step}
              block={item.block}
              line={line}
              sessionId={sessionId}
              onOpenSubagent={onOpenSubagent}
            />
          ))}
        </div>
      )}
    </div>
  );
}

const PROVIDERS = new Set(["claude", "codex", "gemini", "opencode", "kilocode"]);

/**
 * A task handed to another agent, as one line: a robot, the agent's tool,
 * the task's title, and model, time and state. The prompt and the answer it
 * sent back open on click; the agent's own chat opens beside.
 */
function DelegationCard({
  block,
  blockRef,
  sessionId,
  result,
  onOpenSubagent,
}: {
  block: Extract<Block, { kind: "tool_use" }>;
  blockRef: string;
  sessionId: string;
  result: string;
  onOpenSubagent?: OpenChild;
}) {
  const [open, setOpen] = useState(false);
  const elided = "elided" in block.detail && block.detail.elided;
  const lazy = useLazyBlock(sessionId, blockRef, elided);
  const detail = lazy.loaded?.kind === "tool_use" ? lazy.loaded.detail : block.detail;
  let title = "";
  let prompt = "";
  let who = "";
  let model = "";
  let effort = "";
  let child: string | null = null;
  let answer = result;
  if (detail.category === "subagent") {
    title = detail.description || detail.agent_type || "Subagent";
    prompt = detail.prompt;
    who = detail.agent_type || "";
    child = detail.child_session_id;
    answer = detail.result || result;
  } else if (detail.category === "generic") {
    const input = detail.input as Record<string, unknown>;
    const target = (input.target ?? {}) as Record<string, unknown>;
    const options = (target.options ?? {}) as Record<string, unknown>;
    title = String(input.title ?? input.description ?? "Delegated task");
    prompt = String(input.task ?? input.prompt ?? input.message ?? "");
    who = String(target.providerInstanceId ?? target.provider ?? input.agent_type ?? "");
    model = String(target.model ?? input.model ?? "");
    effort = String(options.reasoningEffort ?? options.effort ?? input.reasoning_effort ?? "");
  }
  const provider = who.toLowerCase().replace(/agent$/, "");
  const source = PROVIDERS.has(provider) ? (provider as "claude") : model ? modelSource(model) : null;
  const running = block.status === "running" || block.status === "pending";
  const failed = block.status === "error";
  const meta = [
    model ? modelLabel(model) : who && !PROVIDERS.has(provider) && who !== title ? who : "",
    effort,
    block.duration_ms ? formatSeconds(block.duration_ms) : "",
  ].filter(Boolean);

  return (
    <div className="my-0.5 rounded-md border border-border/60 bg-card/40 text-[0.8125rem]">
      <div className="flex min-w-0 items-center gap-1.5 px-2 py-1">
        <button
          type="button"
          onClick={() => {
            if (!open) lazy.load();
            setOpen(!open);
          }}
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        >
          <ChevronRight
            size={12}
            className={cn("shrink-0 text-muted-foreground transition-transform", open && "rotate-90")}
          />
          <Bot size={13} className="shrink-0 text-muted-foreground" />
          {source && <SourceIcon source={source} className="h-3 w-3" />}
          <span className="min-w-0 truncate" title={title}>
            {title}
          </span>
        </button>
        <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{meta.join(" · ")}</span>
        {running && <span className="ccs-working-dot" title="Working" />}
        {failed && <span className="shrink-0 text-xs text-destructive">failed</span>}
        {child && onOpenSubagent && (
          <button
            type="button"
            onClick={() => onOpenSubagent(child!, title)}
            aria-label="Open this agent's chat beside"
            title="Open this agent's chat beside"
            className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            <Columns2 size={13} />
          </button>
        )}
      </div>
      {open && (
        <div className="space-y-2 border-t border-border/60 px-2.5 py-2">
          {lazy.loading && <p className="text-xs text-muted-foreground">Loading…</p>}
          {prompt && (
            <div>
              <p className="mb-0.5 text-[0.6875rem] text-muted-foreground">Asked</p>
              <p className="whitespace-pre-wrap text-foreground/80">{prompt}</p>
            </div>
          )}
          {answer && (
            <div>
              <p className="mb-0.5 text-[0.6875rem] text-muted-foreground">Answered</p>
              <div className="prose-body text-[0.8125rem]">
                <Markdown text={answer} />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Footer({ turn, answer, sessionId }: { turn: Turn; answer: string; sessionId: string }) {
  const cost = formatCost(turn.cost_usd);
  const at = turn.ended_at ?? turn.started_at;
  return (
    <div className="group/footer mt-1 flex min-h-6 items-center gap-2 text-[0.6875rem] tabular-nums text-muted-foreground/80 opacity-0 transition-opacity delay-300 duration-200 focus-within:opacity-100 group-hover/turn:opacity-100">
      {modelList(turn.models) && <span className="truncate">{modelList(turn.models)}</span>}
      {turn.output_tokens > 0 && (
        <span className="inline-flex items-center gap-0.5" title={`${turn.output_tokens.toLocaleString()} output tokens`}>
          <ArrowUp size={10} strokeWidth={2.5} />
          {formatTokens(turn.output_tokens)}
        </span>
      )}
      {cost && <span title="Standard API price">≈ {cost}</span>}
      {at && <time dateTime={at}>{formatWhen(at)}</time>}
      <span className="ml-auto flex items-center">
        {answer && <CopyButton value={answer} title="Copy answer" />}
        <CopyButton
          value={() => `${location.origin}/chat/${encodeURIComponent(sessionId)}?turn=${turn.index}`}
          title="Copy link to this turn"
        />
      </span>
    </div>
  );
}
