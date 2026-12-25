import type { ReactNode } from "react";
import type { SessionSummary } from "@/lib/types";
import { clientLabel, SOURCE_STYLE } from "@/lib/sources";
import { formatCost, formatWhen, formatTokens } from "@/lib/format";
import { modelList } from "@/lib/models";
import { endingLabel, originLabel } from "./RunMarks";

/**
 * Everything about a chat that is not its conversation: who started it, where,
 * when, how big and what it would cost. Shown on right-click in lists and from
 * the chat's info button, so none of it takes room in the chat itself.
 */
export function ChatDetails({ session }: { session: SessionSummary }) {
  const u = session.usage;
  const cost = formatCost(u.cost_usd);
  const estimate = session.cost_estimate?.estimated_usd;
  const tool = `${SOURCE_STYLE[session.source].label}${session.client ? ` via ${clientLabel(session.client)}` : ""}`;
  const prompts = `${session.user_message_count.toLocaleString()}${session.counts_exact ? "" : "+"}`;
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 px-2 py-1.5 text-[0.75rem]">
      <Row label="Started by">{originLabel(session)}</Row>
      {session.ending && <Row label="Ended">{endingLabel(session.ending)}</Row>}
      <Row label="Tool">{tool}</Row>
      {modelList(session.models) && <Row label="Models">{modelList(session.models)}</Row>}
      <Row label="Machine">{session.device ?? "This PC"}</Row>
      {session.cwd && (
        <Row label="Folder">
          <span className="block truncate" title={session.cwd}>
            {session.cwd}
          </span>
        </Row>
      )}
      {session.created_at && <Row label="Started">{formatWhen(session.created_at)}</Row>}
      {session.updated_at && <Row label="Last active">{formatWhen(session.updated_at)}</Row>}
      <Row label="Prompts">
        {prompts} <span className="text-muted-foreground">of {session.message_count.toLocaleString()} records</span>
      </Row>
      {u.output_tokens > 0 && (
        <Row label="Tokens">
          {formatTokens(u.output_tokens)} out · {formatTokens(u.input_tokens)} in ·{" "}
          {formatTokens(u.cached_tokens)} cached
          {u.thinking_tokens > 0 && ` · ${formatTokens(u.thinking_tokens)} thinking`}
        </Row>
      )}
      {cost ? (
        <Row label="Cost">{cost} recorded</Row>
      ) : estimate != null ? (
        <Row label="API value">
          <span title="What the same tokens cost at standard API prices. Not what you paid.">
            ≈ {formatCost(estimate)}
          </span>
        </Row>
      ) : null}
      {session.subagent_count > 0 && <Row label="Agent runs">{session.subagent_count}</Row>}
      {session.from_archive && <Row label="Copy">CCS backup; the tool deleted it</Row>}
      {session.is_archived && <Row label="Status">Archived in the tool</Row>}
    </dl>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="whitespace-nowrap text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  );
}
