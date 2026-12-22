import {
  memo,
  useCallback,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ArrowDownWideNarrow,
  GitBranch,
  Laptop,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import type { SessionSummary } from "@/lib/types";
import {
  dateGroup,
  formatDateTime,
  formatShortRelative,
  formatTokens,
} from "@/lib/format";
import { SOURCE_STYLE } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { SourceIcon } from "./SourceIcon";
import { RunStatus } from "./RunStatus";
import { RunSpinner } from "./RunSpinner";
import {
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "./ui/sidebar";
import { ToggleGroup, ToggleGroupItem } from "./ui/toggle-group";

export function SessionList({
  sessions,
  sources,
  onSourcesChange,
  filter,
  onFilterChange,
  activeId,
  openIds,
  loading,
  includeSubagents,
  onIncludeSubagentsChange,
  onOpen,
  onPin,
  canSortByLatest,
  onSortByLatest,
}: {
  sessions: SessionSummary[];
  sources: string[];
  onSourcesChange: (value: string[]) => void;
  filter: string;
  onFilterChange: (value: string) => void;
  activeId: string | null;
  openIds: string[];
  loading: boolean;
  includeSubagents: boolean;
  onIncludeSubagentsChange: (value: boolean) => void;
  onOpen: (session: SessionSummary) => void;
  onPin: (session: SessionSummary) => void;
  canSortByLatest: boolean;
  onSortByLatest: () => void;
}) {
  const open = useMemo(() => new Set(openIds), [openIds]);
  // Rows are memoized, so they get stable handlers that call the latest props.
  const handlers = useRef({ onOpen, onPin });
  handlers.current = { onOpen, onPin };
  const openRow = useCallback(
    (session: SessionSummary) => handlers.current.onOpen(session),
    [],
  );
  const pinRow = useCallback(
    (session: SessionSummary) => handlers.current.onPin(session),
    [],
  );
  const { data: availableSources } = useQuery(queries.sources());
  const { data: devices } = useQuery(queries.devices());
  // "" is every machine; the local machine's chats carry device = null.
  const [device, setDevice] = useState("");
  const localName = devices?.find((d) => d.local)?.name ?? "This device";
  const visible = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return sessions.filter((s) => {
      if (device && (s.device ?? localName) !== device) return false;
      return (
        !needle ||
        s.title.toLowerCase().includes(needle) ||
        s.cwd.toLowerCase().includes(needle) ||
        (s.device ?? "").toLowerCase().includes(needle) ||
        s.models.some((m) => m.toLowerCase().includes(needle))
      );
    });
  }, [sessions, filter, device, localName]);
  // Date headings only make sense while rows are in latest-activity order.
  const showGroups = !canSortByLatest && !filter.trim();
  const runningCount = visible.filter(
    (session) => session.run_status === "running",
  ).length;

  return (
    <div className="flex h-full min-w-0 flex-col">
      <SidebarHeader className="gap-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-[13px] font-semibold">History</h2>
          <div className="flex items-center gap-2">
            {sources.length > 0 && (
              <button
                type="button"
                onClick={() => onSourcesChange([])}
                className="rounded px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
                title="Show all sources"
              >
                All sources
              </button>
            )}
            <span className="text-xs tabular-nums text-muted-foreground">
              {loading
                ? "Loading…"
                : `${visible.length} ${visible.length === 1 ? "chat" : "chats"}`}
            </span>
          </div>
        </div>
        <div className="flex min-h-6 items-center justify-between gap-2 text-[11px] text-muted-foreground">
          {runningCount > 0 ? (
            <span
              className="inline-flex items-center gap-1.5 font-medium text-add"
              title="Chats with an unfinished turn and recent activity"
            >
              <RunSpinner size={12} active />
              {runningCount} running
            </span>
          ) : (
            <span title="No chat has an unfinished turn with recent activity">
              Nothing running
            </span>
          )}
          <button
            type="button"
            onClick={onSortByLatest}
            disabled={!canSortByLatest}
            title={
              canSortByLatest
                ? "Newer activity arrived. Rows stay put until you re-sort."
                : "Already in latest-activity order"
            }
            className={cn(
              "inline-flex items-center gap-1 rounded-full px-2 py-0.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              canSortByLatest
                ? "bg-primary/10 font-medium text-foreground hover:bg-primary/20"
                : "opacity-40",
            )}
          >
            <ArrowDownWideNarrow size={12} />
            {canSortByLatest ? "New activity · Sort" : "Latest first"}
          </button>
        </div>
        <ToggleGroup
          type="multiple"
          value={sources}
          onValueChange={onSourcesChange}
          size="sm"
          aria-label="Filter chat sources"
          className="grid grid-cols-5 gap-1"
        >
          {availableSources?.map((source) => {
            const selected = sources.includes(source.id);
            return (
              <ToggleGroupItem
                key={source.id}
                value={source.id}
                disabled={!source.available}
                aria-label={source.display_name}
                title={
                  source.available
                    ? `${source.display_name}: ${source.session_count} chats`
                    : (source.error ?? "No local history found")
                }
                className={cn(
                  "h-8 min-w-0 justify-center gap-1 rounded-md border px-1 text-muted-foreground",
                  selected
                    ? "border-foreground/40 bg-accent text-foreground"
                    : "border-border/70 hover:text-foreground",
                  sources.length > 0 && !selected && "opacity-60",
                )}
              >
                <SourceIcon source={source.id} className="h-4 w-4" />
                <span className="text-[10px] tabular-nums">
                  {source.session_count}
                </span>
              </ToggleGroupItem>
            );
          })}
        </ToggleGroup>
        {devices && devices.length > 1 && (
          <div
            className="flex flex-wrap gap-1"
            role="group"
            aria-label="Filter by device"
          >
            {[
              { name: "", label: "All devices" },
              ...devices.map((d) => ({
                name: d.name,
                label: d.name,
                status: d,
              })),
            ].map((option) => {
              const status = "status" in option ? option.status : null;
              return (
                <button
                  key={option.name || "all"}
                  type="button"
                  onClick={() => setDevice(option.name)}
                  aria-pressed={device === option.name}
                  title={
                    status
                      ? status.local
                        ? `This machine · ${status.session_count} chats`
                        : status.online
                          ? `${status.session_count} chats`
                          : (status.error ?? "Offline")
                      : "Chats from every machine"
                  }
                  className={cn(
                    "inline-flex h-6 items-center gap-1 rounded-full border px-2 text-[11px] transition-colors",
                    device === option.name
                      ? "border-foreground/40 bg-accent text-foreground"
                      : "border-border/70 text-muted-foreground hover:text-foreground",
                  )}
                >
                  {status && (
                    <span
                      className={cn(
                        "h-1.5 w-1.5 rounded-full",
                        status.online ? "bg-add" : "bg-muted-foreground/50",
                      )}
                    />
                  )}
                  {option.label}
                </button>
              );
            })}
          </div>
        )}
        <div className="flex h-9 items-center gap-2 rounded-md border border-input bg-background px-2.5 focus-within:border-ring">
          <Search size={14} className="shrink-0 text-muted-foreground" />
          <input
            value={filter}
            onChange={(event) => onFilterChange(event.target.value)}
            placeholder="Search chats"
            aria-label="Search chats"
            className="min-w-0 flex-1 bg-transparent text-[13px] placeholder:text-muted-foreground focus:outline-none"
          />
          {filter && (
            <button
              type="button"
              onClick={() => onFilterChange("")}
              aria-label="Clear search"
              className="rounded p-0.5 text-muted-foreground hover:text-foreground"
            >
              <X size={13} />
            </button>
          )}
        </div>
      </SidebarHeader>

      <SidebarContent>
        {loading && <ListSkeleton />}
        {!loading && visible.length === 0 && (
          <Empty>No chats match your search.</Empty>
        )}
        <SidebarMenu>
          {visible.map((session, index) => {
            const stamp = session.updated_at ?? session.created_at;
            const group = showGroups ? dateGroup(stamp) : null;
            const previous = visible[index - 1];
            const header =
              group &&
              (index === 0 ||
                group !== dateGroup(previous.updated_at ?? previous.created_at))
                ? group
                : null;
            return (
              <SessionRow
                key={session.id}
                session={session}
                header={header}
                active={activeId === session.id}
                isOpen={open.has(session.id)}
                onOpen={openRow}
                onPin={pinRow}
              />
            );
          })}
        </SidebarMenu>
      </SidebarContent>
      <SidebarFooter className="px-3 py-2.5">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={includeSubagents}
            onChange={(event) => onIncludeSubagentsChange(event.target.checked)}
            className="accent-[hsl(var(--primary))]"
          />
          Include agent runs
        </label>
      </SidebarFooter>
    </div>
  );
}

/**
 * One history row. Memoized: TanStack Query keeps unchanged sessions as the
 * same objects across refetches, so an update re-renders only the rows that
 * changed. Off-screen rows skip layout and paint (`content-visibility`), which
 * keeps a sidebar of thousands of chats smooth while browser find still works.
 */
const SessionRow = memo(function SessionRow({
  session,
  header,
  active,
  isOpen,
  onOpen,
  onPin,
}: {
  session: SessionSummary;
  header: string | null;
  active: boolean;
  isOpen: boolean;
  onOpen: (session: SessionSummary) => void;
  onPin: (session: SessionSummary) => void;
}) {
  const style = SOURCE_STYLE[session.source];
  const stamp = session.updated_at ?? session.created_at;
  return (
    <SidebarMenuItem className="[contain-intrinsic-size:auto_52px] [content-visibility:auto]">
      {header && (
        <div className="px-2 pb-1 pt-3 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground/70 first:pt-1">
          {header}
        </div>
      )}
          <SidebarMenuButton
            isActive={active}
            onClick={() => onOpen(session)}
            onDoubleClick={() => onPin(session)}
            title={`${session.title}\n${style.label}${session.models.length ? ` · ${session.models.join(", ")}` : ""}\n${formatTokens(session.usage.output_tokens)} tokens generated\n${session.cwd}\n${formatDateTime(stamp)}`}
            className={cn(
              "px-2.5 py-2",
              active
                ? "border-border bg-sidebar-accent"
                : "hover:bg-sidebar-accent/60",
            )}
          >
            <div className="flex min-w-0 items-center gap-2">
              <SourceIcon
                source={session.source}
                className={cn(
                  "h-3.5 w-3.5 shrink-0",
                  active ? "text-foreground" : "text-muted-foreground",
                )}
              />
              <span className="min-w-0 flex-1 truncate text-[13px] font-medium leading-5 text-foreground">
                {session.title || "Untitled chat"}
              </span>
              {session.run_status === "running" ? (
                <RunStatus session={session} compact />
              ) : (
                <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
                  {formatShortRelative(stamp)}
                </span>
              )}
            </div>
            <div className="mt-0.5 flex min-w-0 items-center gap-1.5 pl-[22px] text-[11px] leading-4 text-muted-foreground">
              {session.is_subagent && (
                <span className="shrink-0 font-medium text-foreground/80">
                  Agent
                </span>
              )}
              {session.device && (
                <span
                  className="inline-flex shrink-0 items-center gap-0.5"
                  title={`Recorded on ${session.device}`}
                >
                  <Laptop size={11} />
                  {session.device} ·
                </span>
              )}
              {session.is_approval_review && (
                <span className="inline-flex shrink-0 items-center gap-0.5">
                  <ShieldCheck size={11} />
                  Review
                </span>
              )}
              {session.is_archived && (
                <span className="shrink-0 rounded bg-muted px-1 text-[10px]">
                  Archived
                </span>
              )}
              <span className="min-w-0 truncate" title={session.cwd}>
                {session.project?.name || style.label}
              </span>
              {session.user_message_count > 0 && (
                <span className="shrink-0 tabular-nums text-muted-foreground/70">
                  · {session.user_message_count}
                  {session.counts_exact ? "" : "+"} prompt
                  {session.user_message_count === 1 ? "" : "s"}
                </span>
              )}
              {session.subagent_count > 0 && (
                <span
                  className="ml-auto flex shrink-0 items-center gap-0.5"
                  title={`${session.subagent_count} agent runs`}
                >
                  <GitBranch size={11} />
                  {session.subagent_count}
                </span>
              )}
              {isOpen && !active && (
                <span
                  className={cn(
                    "h-1.5 w-1.5 shrink-0 rounded-full bg-muted-foreground/70",
                    session.subagent_count > 0 ? "" : "ml-auto",
                  )}
                  title="Open in a tab"
                />
              )}
            </div>
          </SidebarMenuButton>
    </SidebarMenuItem>
  );
});

function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="p-4 text-[13px] text-muted-foreground">{children}</div>
  );
}

function ListSkeleton() {
  return (
    <div className="space-y-1 p-2" aria-busy="true" aria-label="Loading chats">
      {Array.from({ length: 10 }, (_, index) => (
        <div key={index} className="space-y-1.5 rounded-lg px-3 py-2.5">
          <div className="flex items-center gap-2">
            <div className="h-3.5 w-3.5 animate-pulse rounded-full bg-muted" />
            <div
              className="h-3 animate-pulse rounded bg-muted"
              style={{ width: `${55 + ((index * 17) % 35)}%` }}
            />
          </div>
          <div className="ml-[22px] h-2.5 w-1/3 animate-pulse rounded bg-muted/70" />
        </div>
      ))}
    </div>
  );
}
