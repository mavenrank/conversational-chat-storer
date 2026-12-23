import { GitBranch, Hourglass } from "lucide-react";
import type { SessionSummary } from "@/lib/types";
import { activityOf } from "@/lib/activity";
import { cn } from "@/lib/utils";
import { RunSpinner } from "./RunSpinner";

/**
 * What the chat is doing now. Colour only for meaning: the accent spinner for
 * working, amber for "needs you", muted marks for waiting and stalled.
 */
export function RunStatus({
  session,
  compact = false,
}: {
  session: SessionSummary;
  compact?: boolean;
}) {
  const { state, label, detail } = activityOf(session);
  const title = detail ? `${label} — ${detail}` : label;
  const mark =
    state === "working" ? (
      <span className="inline-flex text-add">
        <RunSpinner />
      </span>
    ) : state === "waiting_on_you" ? (
      <span className="h-2 w-2 rounded-full bg-amber-400" />
    ) : state === "waiting_background" ? (
      <Hourglass size={12} className="text-muted-foreground" />
    ) : state === "delegated" ? (
      <GitBranch size={12} className="text-muted-foreground" />
    ) : state === "stalled" ? (
      <span className="h-2 w-2 rounded-full bg-muted-foreground/50" />
    ) : null;

  if (compact)
    return mark ? (
      <span role="img" aria-label={label} title={title} className="inline-flex shrink-0 items-center">
        {mark}
      </span>
    ) : null;
  return (
    <span
      title={title}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 text-[0.6875rem]",
        state === "waiting_on_you" ? "text-amber-400" : "text-muted-foreground",
      )}
    >
      {mark}
      {label}
    </span>
  );
}
