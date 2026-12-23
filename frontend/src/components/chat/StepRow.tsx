import { memo, useState, type ReactNode } from "react";
import {
  AlignLeft,
  AppWindow,
  Bell,
  Brain,
  ChevronRight,
  CircleAlert,
  FileDiff,
  FilePlus,
  FileText,
  GitBranch,
  Globe,
  Hourglass,
  ListChecks,
  MessageCircleQuestion,
  MessageSquare,
  Search,
  Sparkles,
  Square,
  Terminal,
  Wrench,
} from "lucide-react";
import type { Block, TurnStep } from "@/lib/types";
import type { StepIcon, StepLine } from "@/lib/steps";
import { toolToText } from "@/lib/copy";
import { cn } from "@/lib/utils";
import { Code, Loading, ToolBody, useLazyBlock } from "../BlockView";
import { CopyButton } from "../CopyButton";
import { Markdown } from "../Markdown";

const ICONS: Record<StepIcon, typeof Brain> = {
  think: Brain,
  read: FileText,
  write: FilePlus,
  edit: FileDiff,
  run: Terminal,
  search: Search,
  web: Globe,
  agent: GitBranch,
  wait: Hourglass,
  message: MessageSquare,
  browser: AppWindow,
  plan: ListChecks,
  question: MessageCircleQuestion,
  skill: Sparkles,
  stop: Square,
  tool: Wrench,
  event: Bell,
  narration: AlignLeft,
  error: CircleAlert,
};

export function StepGlyph({ icon, error }: { icon: StepIcon; error?: boolean }) {
  const Icon = ICONS[icon];
  return (
    <Icon
      size={14}
      className={cn("shrink-0", error ? "text-destructive" : "text-muted-foreground")}
    />
  );
}

/** The one-line face of a step: icon, verb, object, outcome. */
export function StepFace({
  line,
  open,
  expandable,
  onToggle,
  trailing,
}: {
  line: StepLine;
  open: boolean;
  expandable: boolean;
  onToggle: () => void;
  trailing?: ReactNode;
}) {
  const narration = line.icon === "narration";
  return (
    <div className="group/step flex min-h-7 items-center gap-1">
      <button
        type="button"
        onClick={onToggle}
        disabled={!expandable}
        aria-expanded={expandable ? open : undefined}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1 text-left text-[0.8125rem] leading-snug transition-colors enabled:hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-default"
      >
        <StepGlyph icon={line.icon} error={line.error} />
        {narration ? (
          <span className="min-w-0 flex-1 truncate text-muted-foreground">{line.verb}</span>
        ) : (
          <span className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <span className={cn("shrink-0 font-medium", line.error && "text-destructive")}>
              {line.verb}
            </span>
            {line.object && (
              <span
                className={cn(
                  "min-w-0 truncate text-foreground/70",
                  line.mono && "font-mono text-[0.75rem]",
                )}
                title={line.object}
              >
                {line.object}
              </span>
            )}
          </span>
        )}
        {line.outcome && (
          <span
            className={cn(
              "shrink-0 text-xs tabular-nums",
              line.error ? "text-destructive" : "text-muted-foreground",
            )}
          >
            {line.outcome}
          </span>
        )}
        {expandable && (
          <ChevronRight
            size={13}
            className={cn(
              "shrink-0 text-muted-foreground/60 opacity-0 transition-[transform,opacity] duration-150 group-hover/step:opacity-100",
              open && "rotate-90 opacity-100",
            )}
          />
        )}
      </button>
      {trailing}
    </div>
  );
}

/** One step: a row that opens in place to show what it did. */
export const StepRow = memo(function StepRow({
  step,
  block,
  line,
  sessionId,
  onOpenSubagent,
}: {
  step: TurnStep;
  block: Block | undefined;
  line: StepLine;
  sessionId: string;
  onOpenSubagent?: (id: string, title: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const elided =
    block?.kind === "thinking"
      ? block.elided
      : block?.kind === "tool_use" && "elided" in block.detail
        ? block.detail.elided
        : false;
  const lazy = useLazyBlock(sessionId, step.ref, elided);
  const full = lazy.loaded ?? block;
  const expandable =
    step.kind === "event"
      ? Boolean(step.text)
      : step.kind === "thinking"
        ? Boolean(block?.kind === "thinking" && (block.text || block.elided))
        : Boolean(block);

  function toggle() {
    if (!open) lazy.load();
    setOpen(!open);
  }

  const copy =
    full?.kind === "tool_use"
      ? () => toolToText(full)
      : full?.kind === "thinking" || full?.kind === "text"
        ? full.text
        : step.text;

  return (
    <div>
      <StepFace
        line={line}
        open={open}
        expandable={expandable}
        onToggle={toggle}
        trailing={
          copy ? (
            <CopyButton
              value={copy}
              title="Copy this step"
              className="opacity-0 transition-opacity group-hover/step:opacity-100"
            />
          ) : undefined
        }
      />
      {open && (
        <div className="animate-slide-up-fade mb-1.5 ml-6 overflow-hidden rounded-lg border border-border/70 bg-card/60">
          {lazy.loading ? (
            <Loading />
          ) : step.kind === "event" ? (
            <div className="max-h-[24rem] overflow-auto whitespace-pre-wrap px-4 py-3 text-[0.8125rem] text-foreground/80">
              {step.text}
            </div>
          ) : full?.kind === "thinking" ? (
            <div className="max-h-[30rem] overflow-auto whitespace-pre-wrap px-4 py-3 text-[0.8125rem] leading-[1.7] text-foreground/75">
              {full.text || "No reasoning text recorded."}
            </div>
          ) : full?.kind === "text" ? (
            <div className="prose-body px-4 py-2">
              <Markdown text={full.text} />
            </div>
          ) : full?.kind === "tool_use" ? (
            <>
              {full.error && (
                <div className="border-b border-border px-4 py-2 text-xs text-destructive">
                  {full.error}
                </div>
              )}
              <ToolBody detail={full.detail} onOpenSubagent={onOpenSubagent} />
            </>
          ) : (
            <Code text="" />
          )}
        </div>
      )}
    </div>
  );
});
