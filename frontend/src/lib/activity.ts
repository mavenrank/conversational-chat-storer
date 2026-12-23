/** What a chat is doing now, in words and a colour, for dots in lists and headers. */

import type { SessionSummary } from "./types";
import { parseTimestamp } from "./format";

export type ActivityState =
  | "working"
  | "stalled"
  | "waiting_on_you"
  | "waiting_background"
  | "delegated"
  | "idle"
  | "settled";

/** A turn left open with no write for this long is shown as stalled. */
export const STALL_MS = 10 * 60 * 1000;

export function activityOf(
  session: Pick<SessionSummary, "run_status" | "updated_at" | "activity">,
  now = Date.now(),
): { state: ActivityState; label: string; detail: string } {
  const state = session.activity?.state ?? (session.run_status === "running" ? "working" : "idle");
  const waiting = session.activity?.waiting_on ?? [];
  if (state === "working") {
    const since = session.updated_at ? now - parseTimestamp(session.updated_at).getTime() : 0;
    if (since > STALL_MS) {
      const minutes = Math.round(since / 60000);
      return {
        state: "stalled",
        label: `No activity for ${minutes}m`,
        detail: "The last turn is unfinished but nothing has been written for a while.",
      };
    }
    const kids = session.activity?.children_running ?? 0;
    return {
      state,
      label: kids ? `Working · ${kids} agent${kids === 1 ? "" : "s"}` : "Working",
      detail: "The agent is working on a turn.",
    };
  }
  if (state === "waiting_on_you")
    return { state, label: "Needs your answer", detail: waiting.join(", ") };
  if (state === "waiting_background")
    return {
      state,
      label: `Waiting on ${waiting.length} task${waiting.length === 1 ? "" : "s"}`,
      detail: waiting.join("\n"),
    };
  if (state === "delegated")
    return { state, label: `${waiting[0] ?? "Agents"} working`, detail: "Waiting for delegated agents." };
  if (state === "settled") return { state, label: "Settled", detail: "Marked settled in T3 Code." };
  return { state: "idle", label: "Idle", detail: "The latest turn ended." };
}

/** States that deserve a mark in a list row instead of the time. */
export function isActive(state: ActivityState): boolean {
  return state !== "idle" && state !== "settled";
}
