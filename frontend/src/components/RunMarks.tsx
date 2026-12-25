import { Bot, CircleSlash, CircleStop, Gauge, ShieldCheck, TriangleAlert, Workflow } from "lucide-react";
import type { Ending, SessionSummary, SourceId } from "@/lib/types";
import { clientLabel } from "@/lib/sources";
import { modelList } from "@/lib/models";
import { cn } from "@/lib/utils";
import { SourceIcon } from "./SourceIcon";

export type Origin = "human" | "agent" | "automation" | "review";

type OriginFields = Pick<
  SessionSummary,
  "is_subagent" | "is_approval_review" | "is_automated" | "automation" | "client"
> & { started_by_agent?: boolean };

/** Who started a chat: you, another agent, a script, or Codex's approval reviewer. */
export function originOf(session: OriginFields): Origin {
  if (session.is_approval_review) return "review";
  if (session.is_subagent || session.started_by_agent) return "agent";
  if (session.is_automated) return "automation";
  return "human";
}

export function originLabel(session: OriginFields): string {
  switch (originOf(session)) {
    case "review":
      return "Approval review";
    case "agent":
      return "Started by an agent";
    case "automation":
      return `Started by ${session.automation || clientLabel(session.client) || "a script"}`;
    default:
      return "Started by you";
  }
}

/**
 * A mark for chats you did not start yourself. Chats you started carry none,
 * so the marks stand out. The same mark is used everywhere a chat is listed.
 */
export function OriginMark({
  session,
  className,
}: {
  session: OriginFields;
  className?: string;
}) {
  const origin = originOf(session);
  if (origin === "human") return null;
  const Icon = origin === "agent" ? Bot : origin === "automation" ? Workflow : ShieldCheck;
  return (
    <span
      role="img"
      aria-label={originLabel(session)}
      title={originLabel(session)}
      className={cn("inline-flex shrink-0 text-muted-foreground", className)}
    >
      <Icon size={12} />
    </span>
  );
}

const ENDINGS: Record<Exclude<Ending, "">, { label: string; icon: typeof Gauge; tone: string }> = {
  usage_limit: { label: "Stopped at the plan's usage limit", icon: Gauge, tone: "text-amber-500" },
  error: { label: "Ended with an error", icon: TriangleAlert, tone: "text-destructive" },
  interrupted: { label: "Interrupted", icon: CircleStop, tone: "text-muted-foreground" },
  stopped: {
    label: "Stopped before finishing (cancelled by the agent or app that ran it)",
    icon: CircleSlash,
    tone: "text-muted-foreground",
  },
};

export function endingLabel(ending: Ending | undefined): string {
  return ending ? ENDINGS[ending].label : "";
}

/** How the last turn ended, when it did not finish normally. */
export function EndingMark({ ending, className }: { ending?: Ending; className?: string }) {
  if (!ending) return null;
  const { label, icon: Icon, tone } = ENDINGS[ending];
  return (
    <span role="img" aria-label={label} title={label} className={cn("inline-flex shrink-0", tone, className)}>
      <Icon size={12} />
    </span>
  );
}

const KNOWN = new Set<string>(["claude", "codex", "opencode", "gemini", "kilocode"]);

/** The tools a chat used: its own, plus any its T3 Code thread switched to. */
export function sourcesOf(session: Pick<SessionSummary, "source" | "thread_chats">): SourceId[] {
  const out: SourceId[] = [session.source];
  for (const id of session.thread_chats ?? []) {
    const source = id.replace(/^@[^/]+\//, "").split(":")[0];
    if (KNOWN.has(source) && !out.includes(source as SourceId)) out.push(source as SourceId);
  }
  return out;
}

export function SourceMarks({
  session,
  className,
}: {
  session: Pick<SessionSummary, "source" | "thread_chats" | "models">;
  className?: string;
}) {
  const sources = sourcesOf(session);
  return (
    <span
      className={cn("inline-flex shrink-0 items-center -space-x-0.5", className)}
      title={modelList(session.models) || undefined}
    >
      {sources.map((source) => (
        <SourceIcon key={source} source={source} className="h-3 w-3" />
      ))}
    </span>
  );
}

