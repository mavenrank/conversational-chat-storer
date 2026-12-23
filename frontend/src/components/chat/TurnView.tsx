import { memo, useMemo, useState } from "react";
import { ArrowUp, Bot, ChevronRight, GitBranch, Link2, ScissorsLineDashed, Terminal } from "lucide-react";
import type { Block, Message, Turn, TurnStep } from "@/lib/types";
import { describeStep, foldSteps, formatSeconds, workSummary, type Folded } from "@/lib/steps";
import { formatCost, formatTime, formatTokens } from "@/lib/format";
import { cn } from "@/lib/utils";
import { SourceIcon } from "../SourceIcon";
import { CopyButton } from "../CopyButton";
import { Markdown } from "../Markdown";
import { useLazyBlock } from "../BlockView";
import { StepFace, StepGlyph, StepRow } from "./StepRow";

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
}: {
  turn: Turn;
  messages: Record<string, Message>;
  sessionId: string;
  onOpenSubagent?: OpenChild;
}) {
  const answer = turn.answer
    .map((ref) => blockAt(messages, ref))
    .filter((b): b is Extract<Block, { kind: "text" }> => b?.kind === "text");
  const answerText = answer.map((b) => b.text).join("\n\n");

  return (
    <article className="turn" data-turn={turn.index}>
      {turn.compacted_before && <CompactedDivider />}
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

function Prompt({ turn, messages }: { turn: Turn; messages: Record<string, Message> }) {
  const text = promptText(turn, messages);
  const [all, setAll] = useState(false);
  const long = text.split("\n").length > 12 || text.length > 1400;
  return (
    <div className="group/prompt mb-3 flex flex-col items-end gap-1.5 pt-6">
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
        <div className="min-w-0 rounded-[0.625rem] bg-user-surface px-3.5 py-2.5 text-[0.875rem] leading-relaxed">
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

/** A task handed to another agent: who, what was asked, what came back. */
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
    who = detail.agent_type || "Subagent";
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
  const provider = who.toLowerCase();
  const running = block.status === "running" || block.status === "pending";

  return (
    <div className="my-1.5 rounded-[0.625rem] border border-border/70 bg-card/50 px-3 py-2.5 text-[0.8125rem]">
      <div className="flex items-center gap-2">
        {PROVIDERS.has(provider) ? (
          <SourceIcon source={provider as "claude"} className="h-3.5 w-3.5" />
        ) : (
          <StepGlyph icon="agent" />
        )}
        <span className="min-w-0 flex-1 truncate font-medium" title={title}>
          {title}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">
          {[who && who !== title ? who : "", model, effort].filter(Boolean).join(" · ")}
          {block.duration_ms ? ` · ${formatSeconds(block.duration_ms)}` : ""}
          {running ? " · working" : block.status === "error" ? " · failed" : ""}
        </span>
      </div>
      {prompt && (
        <p
          className={cn("mt-1.5 whitespace-pre-wrap text-foreground/70", !open && "line-clamp-2")}
        >
          {prompt}
        </p>
      )}
      {answer && (
        <div className={cn("mt-2 border-t border-border/60 pt-2", !open && "line-clamp-3")}>
          <div className="prose-body text-[0.8125rem]">
            <Markdown text={answer} />
          </div>
        </div>
      )}
      <div className="mt-1.5 flex items-center gap-3 text-xs">
        {(elided || prompt.length > 160 || answer.length > 240) && (
          <button
            type="button"
            onClick={() => {
              if (!open) lazy.load();
              setOpen(!open);
            }}
            className="text-muted-foreground hover:text-foreground"
          >
            {lazy.loading ? "Loading…" : open ? "Show less" : "Show all"}
          </button>
        )}
        {child && onOpenSubagent && (
          <button
            type="button"
            onClick={() => onOpenSubagent(child!, title)}
            className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
          >
            <GitBranch size={12} /> Open beside
          </button>
        )}
      </div>
    </div>
  );
}

function Footer({ turn, answer, sessionId }: { turn: Turn; answer: string; sessionId: string }) {
  const cost = formatCost(turn.cost_usd);
  const at = turn.ended_at ?? turn.started_at;
  return (
    <div className="group/footer mt-1.5 flex min-h-6 items-center gap-2 text-[0.6875rem] tabular-nums text-muted-foreground/80">
      {turn.models.length > 0 && <span className="truncate">{turn.models.join(", ")}</span>}
      {turn.output_tokens > 0 && (
        <span className="inline-flex items-center gap-0.5" title={`${turn.output_tokens.toLocaleString()} output tokens`}>
          <ArrowUp size={10} strokeWidth={2.5} />
          {formatTokens(turn.output_tokens)}
        </span>
      )}
      {cost && <span title="Standard API price">≈ {cost}</span>}
      {at && <time title={at}>{formatTime(at)}</time>}
      <span className="ml-auto flex items-center opacity-0 transition-opacity group-hover/footer:opacity-100">
        {answer && <CopyButton value={answer} title="Copy answer" />}
        <CopyButton
          value={() => `${location.origin}/chat/${encodeURIComponent(sessionId)}?turn=${turn.index}`}
          title="Copy link to this turn"
        />
      </span>
    </div>
  );
}
