import { useState, type ReactNode } from "react";
import {
  ArchiveRestore,
  ArrowUp,
  Bot,
  ChevronRight,
  FileQuestion,
  RotateCw,
  Download,
  GitBranch,
  Laptop,
  MessagesSquare,
  Rows3,
  ShieldCheck,
  TextSearch,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { api, isNotFound } from "@/lib/api";
import type { SessionDetail, SessionSummary } from "@/lib/types";
import { clientLabel, SOURCE_STYLE } from "@/lib/sources";
import { formatCost, formatDateTime, formatTokens } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";
import { SourceIcon } from "./SourceIcon";
import { RunStatus } from "./RunStatus";
import { ProjectBadge } from "./ProjectBadge";
import { CopyButton } from "./CopyButton";
import { MessageView } from "./MessageView";
import { ChatView } from "./chat/ChatView";
import { FamilyPanel } from "./chat/FamilyPanel";
import { usePrefs } from "@/lib/prefs";

export function TranscriptView({
  sessionId,
  onOpenSubagent,
  compact = false,
  showApprovalReviews = false,
  onClose,
}: {
  sessionId: string | null;
  /** Offered when the chat no longer exists, e.g. a tab restored after the source deleted it. */
  onClose?: () => void;
  onOpenSubagent?: (
    id: string,
    title: string,
    isApprovalReview?: boolean,
  ) => void;
  compact?: boolean;
  showApprovalReviews?: boolean;
}) {
  const { data, isLoading, error, refetch, isFetching } = useQuery({
    ...queries.session(sessionId ?? ""),
    enabled: Boolean(sessionId),
  });
  if (!sessionId)
    return (
      <Notice>
        <div className="max-w-xs text-center">
          <p className="text-sm font-medium text-foreground">
            Choose a chat from history
          </p>
          <p className="mt-2 text-[0.8125rem] leading-relaxed">
            Click to preview. Double-click to keep it open in a tab.
          </p>
        </div>
      </Notice>
    );
  if (isLoading) return <TranscriptSkeleton />;
  if (isNotFound(error))
    return (
      <Notice>
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <FileQuestion size={28} className="text-muted-foreground/70" />
          <div>
            <p className="text-sm font-medium text-foreground">
              This chat is no longer in your history
            </p>
            <p className="mt-1.5 text-[0.8125rem] leading-relaxed">
              Its source tool removed or moved the transcript since this tab was
              opened.
            </p>
          </div>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Close tab
            </button>
          )}
        </div>
      </Notice>
    );
  if (error || !data)
    return (
      <Notice>
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <p className="text-sm font-medium text-destructive">
            Could not load this chat
          </p>
          <p className="break-all text-xs">{String(error ?? "No data")}</p>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-accent disabled:opacity-50"
          >
            <RotateCw size={12} className={isFetching ? "animate-spin" : ""} />
            Try again
          </button>
        </div>
      </Notice>
    );

  return (
    <section
      className="transcript flex h-full min-w-0 flex-col"
      aria-label={data.title}
    >
      <ChatHeader
        data={data}
        compact={compact}
        onOpenSubagent={onOpenSubagent}
        showApprovalReviews={showApprovalReviews}
      />
      <div className="transcript-messages min-h-0 min-w-0 flex-1 overflow-y-auto overflow-x-hidden">
        {/* A readable measure: very wide panes made long replies hard to scan. */}
        <div className="mx-auto w-full max-w-[60rem] pb-10">
          {data.messages.map((message, index) => (
            <MessageView
              key={message.id || index}
              message={message}
              messageIndex={index}
              sessionId={data.id}
              continued={
                index > 0 &&
                data.messages[index - 1].role === message.role &&
                message.role !== "user"
              }
              onOpenSubagent={onOpenSubagent}
            />
          ))}
          {data.messages.length === 0 && (
            <Notice>No renderable messages</Notice>
          )}
        </div>
      </div>
    </section>
  );
}

/** Title, source, machine, project, status, size and cost of a chat. */
export function ChatHeader({
  data,
  compact = false,
  onOpenSubagent,
  showApprovalReviews = false,
  onFind,
}: {
  data: SessionDetail;
  compact?: boolean;
  onOpenSubagent?: (id: string, title: string, isApprovalReview?: boolean) => void;
  showApprovalReviews?: boolean;
  /** Opens find in this chat. */
  onFind?: () => void;
}) {
  const cost = formatCost(data.usage.cost_usd);
  const estimate = data.cost_estimate;
  const source = SOURCE_STYLE[data.source];
  return (
  <header className="transcript-header max-h-[50%] shrink-0 overflow-y-auto border-b border-border bg-background px-4 py-3">
    <div className="flex items-start gap-3">
      <h1 className="min-w-0 flex-1 break-words text-[1rem] font-semibold leading-snug tracking-tight">
        {data.title}
      </h1>
      {!compact && (
        <div className="flex shrink-0 items-center gap-1">
          {onFind && (
            <button
              type="button"
              onClick={onFind}
              aria-label="Find in this chat"
              title="Find in this chat (Ctrl+F)"
              className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <TextSearch size={15} />
            </button>
          )}
          <LayoutToggle />
          <CopyButton
            title="Copy chat as Markdown"
            value={() => api.markdown(data.id)}
            className="h-7 w-7 justify-center p-0"
          />
          <a
            href={`/api/sessions/${encodeURI(data.id)}/markdown`}
            download={`${data.id.replace(/[:/\\]/g, "_")}.md`}
            aria-label="Export chat as Markdown"
            title="Export chat as Markdown"
            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Download size={15} />
          </a>
        </div>
      )}
    </div>
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
      <span
        className="inline-flex items-center gap-1.5 font-medium text-foreground"
        title={data.client ? `Started in ${clientLabel(data.client)}` : undefined}
      >
        <SourceIcon source={data.source} className="h-3.5 w-3.5" />
        {source.label}
        {data.client && !data.is_automated && (
          <span className="font-normal text-muted-foreground">
            via {clientLabel(data.client)}
          </span>
        )}
      </span>
      {data.is_automated && (
        <span
          className="inline-flex items-center gap-1"
          title="Started by a script or app, not typed in a chat app"
        >
          <Bot size={12} />
          {data.automation || clientLabel(data.client)}
        </span>
      )}
      {data.from_archive && (
        <span
          className="inline-flex items-center gap-1"
          title="The tool no longer has this chat. This is CCS's backup copy."
        >
          <ArchiveRestore size={12} />
          Backup copy
        </span>
      )}
      {data.device && (
        <span
          className="inline-flex items-center gap-1"
          title={`Recorded on ${data.device}`}
        >
          <Laptop size={12} />
          {data.device}
        </span>
      )}
      <ProjectBadge sessionId={data.id} />
      <RunStatus session={data} />
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="cursor-default whitespace-nowrap tabular-nums">
            {data.user_message_count} prompts
          </span>
        </TooltipTrigger>
        <TooltipContent>{data.message_count} turns in total</TooltipContent>
      </Tooltip>
      {data.usage.output_tokens > 0 && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="flex cursor-default items-center gap-1 whitespace-nowrap tabular-nums">
              <ArrowUp size={12} />
              {formatTokens(data.usage.output_tokens)}
            </span>
          </TooltipTrigger>
          <TooltipContent>
            <div>Output {data.usage.output_tokens.toLocaleString()}</div>
            <div>Input {data.usage.input_tokens.toLocaleString()}</div>
            <div>Cached {data.usage.cached_tokens.toLocaleString()}</div>
            <div>
              Thinking {data.usage.thinking_tokens.toLocaleString()}
            </div>
          </TooltipContent>
        </Tooltip>
      )}
      {cost ? (
        <span className="tabular-nums" title="Cost recorded by the source">
          Recorded {cost}
        </span>
      ) : estimate?.estimated_usd != null ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="cursor-default tabular-nums">
              ≈ {formatCost(estimate.estimated_usd)}
              {!estimate.complete
                ? " · partial"
                : estimate.approximate
                  ? " · rough"
                  : ""}
            </span>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">
            Standard API price from the {estimate.rates_verified_at} price lists.{" "}
            This is not a subscription charge.
            {estimate.unpriced_requests > 0 &&
              ` ${estimate.unpriced_requests} requests could not be priced.`}
            {estimate.missing_usage_tokens > 0 &&
              " Some token usage is missing or could not be priced."}
            {estimate.is_stale && " New activity is waiting to be priced."}
            {estimate.approximate &&
              " Only token totals were recorded, so this uses one model's base rate without long-context surcharges."}
            {estimate.included_models.length > 0 &&
              ` ${estimate.included_models.join(", ")} is included in plans and has no API price.`}
            {estimate.calculated_at &&
              ` Calculated ${formatDateTime(estimate.calculated_at)}.`}
          </TooltipContent>
        </Tooltip>
      ) : estimate?.no_usage ? (
        <span
          className="text-[0.6875rem]"
          title="The tool recorded no token usage for this chat"
        >
          No usage recorded
        </span>
      ) : estimate?.complete && estimate.included_models.length > 0 ? (
        <span
          className="text-[0.6875rem]"
          title={`${estimate.included_models.join(", ")} is included in plans and not sold on the API`}
        >
          Included in plan
        </span>
      ) : (
        <span
          className="text-[0.6875rem]"
          title={
            estimate
              ? `No rate yet for ${estimate.unpriced_models.join(", ") || "this model"}`
              : "Cost estimates are calculated in the background"
          }
        >
          {estimate ? "Cost unavailable" : "Cost pending"}
        </span>
      )}
      {data.is_archived && (
        <span className="rounded border border-border px-1.5 py-0.5">
          Archived
        </span>
      )}
    </div>
    {data.updated_at && (
      <p
        className="mt-2 text-[0.6875rem] leading-relaxed text-muted-foreground"
        title="Last activity"
      >
        Last active {formatDateTime(data.updated_at)}
      </p>
    )}
    <details className="mt-1.5 text-xs text-muted-foreground">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded py-0.5 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Chat details <ChevronRight size={12} className="details-chevron" />
      </summary>
      <div className="space-y-1.5 pb-1 pt-2 text-[0.6875rem] leading-relaxed">
        {data.created_at && (
          <p>Created {formatDateTime(data.created_at)}</p>
        )}
        {(data.usage.cache_write_tokens > 0 ||
          data.usage.cache_write_1h_tokens > 0) && (
          <p>
            Cache writes:{" "}
            {(
              data.usage.cache_write_tokens +
              data.usage.cache_write_1h_tokens
            ).toLocaleString()}{" "}
            tokens
          </p>
        )}
        {data.models.length > 0 && (
          <p className="break-words">Models: {data.models.join(", ")}</p>
        )}
        {data.cwd && <p className="break-all">Workspace: {data.cwd}</p>}
        {data.fork_count > 0 && (
          <p>
            {data.fork_count} earlier transcript
            {data.fork_count === 1 ? "" : "s"} of this conversation.
          </p>
        )}
      </div>
    </details>
    <FamilyPanel sessionId={data.id} onOpenBeside={onOpenSubagent} />
    {showApprovalReviews &&
      (data.approval_reviews?.length ?? 0) > 0 &&
      onOpenSubagent && (
        <SubagentList
          subagents={data.approval_reviews}
          onOpen={onOpenSubagent}
          approvalReviews
        />
      )}
  </header>
  );
}

function SubagentList({
  subagents,
  onOpen,
  approvalReviews = false,
}: {
  subagents: SessionSummary[];
  onOpen: (id: string, title: string, isApprovalReview?: boolean) => void;
  approvalReviews?: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-1.5">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded py-1 text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronRight
          size={12}
          className={cn("transition-transform", open && "rotate-90")}
        />
        {approvalReviews ? (
          <ShieldCheck size={12} />
        ) : (
          <GitBranch size={12} className="text-agent" />
        )}
        {subagents.length} {approvalReviews ? "approval reviews" : "agent runs"}
      </button>
      {open && (
        <div className="mt-1 grid max-h-28 gap-1 overflow-y-auto rounded-md border border-border bg-muted/20 p-1.5">
          {subagents.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => onOpen(s.id, s.title, approvalReviews)}
              className="flex items-center gap-2 rounded px-2 py-1.5 text-left text-xs hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {approvalReviews ? (
                <ShieldCheck size={12} className="shrink-0" />
              ) : (
                <GitBranch size={12} className="shrink-0 text-agent" />
              )}
              <span className="truncate">{s.title}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Switches between the turn view and every record as stored. */
function LayoutToggle() {
  const layout = usePrefs((p) => p.chatLayout);
  const set = usePrefs((p) => p.set);
  const turns = layout === "turns";
  return (
    <button
      type="button"
      onClick={() => set({ chatLayout: turns ? "records" : "turns" })}
      aria-label={turns ? "Show every record" : "Show as turns"}
      title={turns ? "Show every record as stored" : "Show as turns: prompt, work, answer"}
      className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {turns ? <Rows3 size={15} /> : <MessagesSquare size={15} />}
    </button>
  );
}

/** The chat in the reader's chosen layout. */
export function Transcript({
  turn,
  ...props
}: Parameters<typeof TranscriptView>[0] & { turn?: number }) {
  const layout = usePrefs((p) => p.chatLayout);
  if (layout === "turns" && props.sessionId)
    return <ChatView {...props} sessionId={props.sessionId} initialTurn={turn} />;
  return <TranscriptView {...props} />;
}

export function Notice({
  children,
  tone = "normal",
}: {
  children: ReactNode;
  tone?: "normal" | "error";
}) {
  return (
    <div
      className={cn(
        "flex h-full items-center justify-center p-5 text-[0.8125rem]",
        tone === "error" ? "text-destructive" : "text-muted-foreground",
      )}
    >
      {children}
    </div>
  );
}

export function TranscriptSkeleton() {
  return (
    <div
      className="flex h-full flex-col"
      aria-busy="true"
      aria-label="Loading chat"
    >
      <div className="space-y-2.5 border-b border-border px-4 py-3">
        <div className="h-5 w-2/3 animate-pulse rounded bg-muted" />
        <div className="flex gap-2">
          <div className="h-5 w-16 animate-pulse rounded bg-muted" />
          <div className="h-5 w-20 animate-pulse rounded bg-muted" />
          <div className="h-5 w-14 animate-pulse rounded bg-muted" />
        </div>
      </div>
      <div className="space-y-4 p-4">
        {[0.9, 0.6, 0.75].map((width, index) => (
          <div
            key={index}
            className="space-y-2 rounded-lg border border-border/60 p-3"
          >
            <div className="h-3 w-12 animate-pulse rounded bg-muted" />
            <div
              className="h-3 animate-pulse rounded bg-muted"
              style={{ width: `${width * 100}%` }}
            />
            <div className="h-3 w-1/2 animate-pulse rounded bg-muted" />
          </div>
        ))}
      </div>
    </div>
  );
}
