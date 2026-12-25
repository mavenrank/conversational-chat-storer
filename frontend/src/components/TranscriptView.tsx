import type { ReactNode } from "react";
import { ArchiveRestore, Info, MessagesSquare, Rows3, TextSearch } from "lucide-react";
import type { SessionDetail } from "@/lib/types";
import { activityOf, isActive } from "@/lib/activity";
import { cn } from "@/lib/utils";
import { RunStatus } from "./RunStatus";
import { ProjectBadge } from "./ProjectBadge";
import { ChatView } from "./chat/ChatView";
import { FamilyMenu } from "./chat/FamilyPanel";
import { EndingMark, OriginMark } from "./RunMarks";
import { ChatMenuBody } from "./ChatContextMenu";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import { usePrefs } from "@/lib/prefs";

/**
 * One line: the title, its project, and only what is worth a glance (working,
 * how it ended). Who started it, the tool, prompts, tokens, cost and dates are
 * behind the info button, the same details a right-click in the sidebar shows.
 */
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
  return (
    <header className="transcript-header flex h-10 shrink-0 items-center gap-2 border-b border-border bg-background pl-3 pr-1.5">
      <OriginMark session={data} />
      <h1 className="min-w-0 truncate text-[0.875rem] font-medium" title={data.title}>
        {data.title}
      </h1>
      {!compact && (
        <span className="hidden min-w-0 shrink text-xs text-muted-foreground @[30rem]/transcript:inline-flex">
          <ProjectBadge sessionId={data.id} fallback={data.project?.name} />
        </span>
      )}
      {isActive(activityOf(data).state) && <RunStatus session={data} />}
      <EndingMark ending={data.ending} />
      {data.from_archive && (
        <span title="The tool deleted this chat; this is CCS's backup copy" className="text-muted-foreground">
          <ArchiveRestore size={12} />
        </span>
      )}
      <span className="ml-auto" />
      {!compact && (
        <>
          <FamilyMenu
            sessionId={data.id}
            onOpenBeside={onOpenSubagent}
            reviews={showApprovalReviews ? (data.approval_reviews ?? []) : []}
          />
          {onFind && (
            <button
              type="button"
              onClick={onFind}
              aria-label="Find in this chat"
              title="Find in this chat (Ctrl+F)"
              className={HEADER_BUTTON}
            >
              <TextSearch size={14} />
            </button>
          )}
          <LayoutToggle />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button type="button" aria-label="Chat details" title="Chat details" className={HEADER_BUTTON}>
                <Info size={14} />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-80">
              <ChatMenuBody session={data} Item={DropdownMenuItem} Separator={DropdownMenuSeparator} />
            </DropdownMenuContent>
          </DropdownMenu>
        </>
      )}
    </header>
  );
}

const HEADER_BUTTON =
  "inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-accent";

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
      className={HEADER_BUTTON}
    >
      {turns ? <Rows3 size={14} /> : <MessagesSquare size={14} />}
    </button>
  );
}

/**
 * The chat in the reader's chosen layout. Both layouts load the same pages of
 * turns, newest first, so a chat with thousands of records opens as fast in
 * either and only what is on screen is rendered.
 */
export function Transcript({
  sessionId,
  turn,
  ...props
}: {
  sessionId: string;
  turn?: number;
  onClose?: () => void;
  onOpenSubagent?: (id: string, title: string, isApprovalReview?: boolean) => void;
  compact?: boolean;
  showApprovalReviews?: boolean;
}) {
  const layout = usePrefs((p) => p.chatLayout);
  return (
    <ChatView
      key={layout}
      {...props}
      sessionId={sessionId}
      initialTurn={turn}
      layout={layout === "records" ? "records" : "turns"}
    />
  );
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
