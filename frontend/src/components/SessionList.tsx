import {
  memo,
  useCallback,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePrefetchChat } from "@/lib/prefetch";

/** Modifier keys decide between this tab and a new browser tab. */
export type OpenEvent = { ctrlKey?: boolean; metaKey?: boolean; button?: number };
import {
  ArchiveRestore,
  FolderGit2,
  ArrowDownWideNarrow,
  Bot,
  ChevronDown,
  GitBranch,
  Laptop,
  Pin,
  PinOff,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import type { DeltaMatches, DeviceStatus, SessionSummary } from "@/lib/types";
import {
  dateGroup,
  formatDateTime,
  formatShortRelative,
  formatTokens,
} from "@/lib/format";
import { clientLabel, SOURCE_STYLE } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { SourceIcon } from "./SourceIcon";
import { RunStatus } from "./RunStatus";
import { RunSpinner } from "./RunSpinner";
import { activityOf, isActive } from "@/lib/activity";
import {
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "./ui/sidebar";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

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
  onOpen: (session: SessionSummary, event?: OpenEvent) => void;
  onPin: (session: SessionSummary) => void;
  canSortByLatest: boolean;
  onSortByLatest: () => void;
}) {
  const open = useMemo(() => new Set(openIds), [openIds]);
  // Rows are memoized, so they get stable handlers that call the latest props.
  const handlers = useRef({ onOpen, onPin });
  handlers.current = { onOpen, onPin };
  const openRow = useCallback(
    (session: SessionSummary, event?: OpenEvent) =>
      handlers.current.onOpen(session, event),
    [],
  );
  const pinRow = useCallback(
    (session: SessionSummary) => handlers.current.onPin(session),
    [],
  );
  const { data: devices } = useQuery(queries.devices());
  const { data: delta } = useQuery(queries.delta());
  // "" is every machine; the local machine's chats carry device = null.
  const [device, setDevice] = useState("");
  // "" is every project (Delta's projects, matched by each chat's folder).
  const [project, setProject] = useState("");
  const [showAutomated, setShowAutomated] = useStoredFlag(
    "ccsweb.showAutomated",
  );
  const localName = devices?.find((d) => d.local)?.name ?? "This device";
  const automatedCount = useMemo(
    () => sessions.filter((s) => s.is_automated).length,
    [sessions],
  );
  const visible = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return sessions.filter((s) => {
      if (!showAutomated && s.is_automated) return false;
      if (device && (s.device ?? localName) !== device) return false;
      const link = delta?.sessions[s.id];
      if (project && link?.project !== project) return false;
      const projectName = link ? (delta?.projects[link.project]?.name ?? "") : "";
      return (
        !needle ||
        projectName.toLowerCase().includes(needle) ||
        s.title.toLowerCase().includes(needle) ||
        s.cwd.toLowerCase().includes(needle) ||
        (s.device ?? "").toLowerCase().includes(needle) ||
        s.automation.toLowerCase().includes(needle) ||
        s.models.some((m) => m.toLowerCase().includes(needle))
      );
    });
  }, [sessions, filter, device, localName, showAutomated, project, delta]);
  // Date headings only make sense while rows are in latest-activity order.
  const showGroups = !canSortByLatest && !filter.trim();
  const runningCount = visible.filter(
    (session) => session.run_status === "running",
  ).length;

  return (
    <div className="flex h-full min-w-0 flex-col">
      <SidebarHeader className="gap-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-[0.8125rem] font-semibold">History</h2>
          <span className="text-xs tabular-nums text-muted-foreground">
            {loading
              ? "Loading…"
              : `${visible.length.toLocaleString()} ${visible.length === 1 ? "chat" : "chats"}`}
          </span>
        </div>
        <div className="flex items-center gap-1">
          <SourceFilter value={sources} onChange={onSourcesChange} />
          {devices && devices.length > 1 && (
            <DeviceFilter
              devices={devices}
              value={device}
              onChange={setDevice}
            />
          )}
        </div>
        {delta?.available && (
          <ProjectFilter
            delta={delta}
            sessions={sessions}
            value={project}
            onChange={setProject}
          />
        )}
        <div className="flex h-9 items-center gap-2 rounded-md border border-input bg-background px-2.5 focus-within:border-ring">
          <Search size={14} className="shrink-0 text-muted-foreground" />
          <input
            value={filter}
            onChange={(event) => onFilterChange(event.target.value)}
            placeholder="Search chats"
            aria-label="Search chats"
            className="min-w-0 flex-1 bg-transparent text-[0.8125rem] placeholder:text-muted-foreground focus:outline-none"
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
        <div className="flex min-h-5 items-center justify-between gap-2 text-[0.6875rem] text-muted-foreground">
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
              "inline-flex items-center gap-1 rounded px-1 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              canSortByLatest
                ? "font-medium text-foreground hover:bg-accent"
                : "opacity-50",
            )}
          >
            <ArrowDownWideNarrow size={12} />
            {canSortByLatest ? "New activity · Sort" : "Latest first"}
          </button>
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
      <SidebarFooter className="gap-1.5 px-3 py-2.5">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={includeSubagents}
            onChange={(event) => onIncludeSubagentsChange(event.target.checked)}
            className="accent-[hsl(var(--primary))]"
          />
          Include agent runs
        </label>
        <label
          className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground"
          title="Chats started by scripts and apps (Cadence, claude -p, codex exec) rather than typed by you"
        >
          <input
            type="checkbox"
            checked={showAutomated}
            onChange={(event) => setShowAutomated(event.target.checked)}
            className="accent-[hsl(var(--primary))]"
          />
          Include automated runs
          {automatedCount > 0 && (
            <span className="tabular-nums text-muted-foreground/70">
              {automatedCount.toLocaleString()}
            </span>
          )}
        </label>
      </SidebarFooter>
    </div>
  );
}

/** A boolean kept in localStorage. */
function useStoredFlag(key: string) {
  const [value, setValue] = useState(() => localStorage.getItem(key) === "true");
  const set = useCallback(
    (next: boolean) => {
      localStorage.setItem(key, String(next));
      setValue(next);
    },
    [key],
  );
  return [value, set] as const;
}

const PINNED_KEY = "ccsweb.pinnedSources";
const MAX_DEFAULT_PINS = 4;

/**
 * A few pinned sources one click away; every other source lives in the menu.
 * Pins are yours to change, so a tool you stop using can leave the bar instead
 * of the bar growing one button per lab.
 */
function SourceFilter({
  value,
  onChange,
}: {
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const { data: available } = useQuery(queries.sources());
  const [stored, setStored] = useState<string[] | null>(() => {
    try {
      const raw = localStorage.getItem(PINNED_KEY);
      return raw ? (JSON.parse(raw) as string[]) : null;
    } catch {
      return null;
    }
  });
  const sources = useMemo(
    () =>
      (available ?? [])
        .slice()
        .sort((a, b) => b.session_count - a.session_count),
    [available],
  );
  // Until you choose, pin the busiest tools.
  const pinned =
    stored ??
    sources
      .filter((s) => s.available && s.session_count > 0)
      .slice(0, MAX_DEFAULT_PINS)
      .map((s) => s.id);
  const togglePin = (id: string) => {
    const next = pinned.includes(id)
      ? pinned.filter((p) => p !== id)
      : [...pinned, id];
    localStorage.setItem(PINNED_KEY, JSON.stringify(next));
    setStored(next);
  };
  const toggle = (id: string) =>
    onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  const shown = sources.filter(
    (s) => pinned.includes(s.id) || value.includes(s.id),
  );
  const hiddenSelected = value.filter(
    (id) => !shown.some((s) => s.id === id),
  ).length;

  return (
    <div
      className="flex min-w-0 flex-1 items-center gap-0.5"
      role="group"
      aria-label="Filter by source"
    >
      {shown.map((source) => {
        const selected = value.includes(source.id);
        return (
          <button
            key={source.id}
            type="button"
            onClick={() => toggle(source.id)}
            aria-pressed={selected}
            title={`${source.display_name}: ${source.session_count} chats on this machine`}
            className={cn(
              "inline-flex h-7 min-w-0 items-center gap-1 rounded-md px-1.5 text-[0.6875rem] tabular-nums text-muted-foreground transition-colors hover:bg-accent hover:text-foreground",
              selected && "bg-accent text-foreground",
              value.length > 0 && !selected && "opacity-50",
            )}
          >
            <SourceIcon source={source.id} className="h-3.5 w-3.5" />
            {source.session_count}
          </button>
        );
      })}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label="All sources"
            title="All sources and pins"
            className={cn(
              "inline-flex h-7 items-center gap-0.5 rounded-md px-1.5 text-[0.6875rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground data-[state=open]:bg-accent",
              hiddenSelected > 0 && "text-foreground",
            )}
          >
            <SlidersHorizontal size={13} />
            {hiddenSelected > 0 && <span>+{hiddenSelected}</span>}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-60">
          <DropdownMenuLabel>Show sources</DropdownMenuLabel>
          {sources.map((source) => (
            <div key={source.id} className="flex items-center">
              <DropdownMenuCheckboxItem
                checked={value.includes(source.id)}
                onCheckedChange={() => toggle(source.id)}
                disabled={!source.available}
                className="flex-1"
              >
                <SourceIcon source={source.id} className="h-3.5 w-3.5" />
                <span className="flex-1">{source.display_name}</span>
                <span className="text-[0.6875rem] tabular-nums text-muted-foreground">
                  {source.session_count}
                </span>
              </DropdownMenuCheckboxItem>
              <button
                type="button"
                onClick={() => togglePin(source.id)}
                aria-label={
                  pinned.includes(source.id)
                    ? `Unpin ${source.display_name}`
                    : `Pin ${source.display_name}`
                }
                title={
                  pinned.includes(source.id)
                    ? "Pinned to the bar. Click to unpin."
                    : "Pin to the bar"
                }
                className={cn(
                  "ml-0.5 rounded-md p-1.5 hover:bg-accent",
                  pinned.includes(source.id)
                    ? "text-foreground"
                    : "text-muted-foreground/50",
                )}
              >
                {pinned.includes(source.id) ? (
                  <Pin size={12} />
                ) : (
                  <PinOff size={12} />
                )}
              </button>
            </div>
          ))}
          {value.length > 0 && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => onChange([])}>
                Show every source
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function ProjectFilter({
  delta,
  sessions,
  value,
  onChange,
}: {
  delta: DeltaMatches;
  sessions: SessionSummary[];
  value: string;
  onChange: (value: string) => void;
}) {
  // Only projects that have chats in the current listing, busiest first.
  const counts = useMemo(() => {
    const result = new Map<string, number>();
    for (const s of sessions) {
      const id = delta.sessions[s.id]?.project;
      if (id) result.set(id, (result.get(id) ?? 0) + 1);
    }
    return [...result].sort((a, b) => b[1] - a[1]);
  }, [delta, sessions]);
  const name = (id: string) => delta.projects[id]?.name ?? id;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          title="Projects come from Delta, matched by each chat's folder"
          className={cn(
            "-mt-1 inline-flex h-7 max-w-full items-center gap-1.5 self-start rounded-md px-1.5 text-[0.6875rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground data-[state=open]:bg-accent",
            value && "text-foreground",
          )}
        >
          <FolderGit2 size={13} className="shrink-0" />
          <span className="truncate">{value ? name(value) : "All projects"}</span>
          <ChevronDown size={12} className="shrink-0" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[24rem] w-64 overflow-y-auto">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          <DropdownMenuRadioItem value="">
            <span className="flex-1">All projects</span>
          </DropdownMenuRadioItem>
          <DropdownMenuSeparator />
          {counts.map(([id, count]) => (
            <DropdownMenuRadioItem key={id} value={id}>
              <span className="flex-1 truncate">{name(id)}</span>
              <span className="text-[0.6875rem] tabular-nums text-muted-foreground">
                {count}
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function DeviceFilter({
  devices,
  value,
  onChange,
}: {
  devices: DeviceStatus[];
  value: string;
  onChange: (value: string) => void;
}) {
  const offline = devices.filter((d) => !d.online).length;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          title={
            offline
              ? `${offline} ${offline === 1 ? "machine is" : "machines are"} offline`
              : "Every machine is online"
          }
          className={cn(
            "inline-flex h-7 max-w-[45%] shrink-0 items-center gap-1 rounded-md px-1.5 text-[0.6875rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground data-[state=open]:bg-accent",
            value && "text-foreground",
          )}
        >
          <Laptop size={13} className="shrink-0" />
          <span className="truncate">{value || "All machines"}</span>
          <ChevronDown size={12} className="shrink-0" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          <DropdownMenuRadioItem value="">
            <span className="flex-1">All machines</span>
          </DropdownMenuRadioItem>
          <DropdownMenuSeparator />
          {devices.map((d) => (
            <DropdownMenuRadioItem
              key={d.name}
              value={d.name}
              title={d.online ? undefined : (d.error ?? "Offline")}
            >
              <span className="flex-1 truncate">
                {d.name}
                {d.local && (
                  <span className="text-muted-foreground"> · this PC</span>
                )}
              </span>
              <span className="text-[0.6875rem] tabular-nums text-muted-foreground">
                {d.online ? d.session_count : "offline"}
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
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
  onOpen: (session: SessionSummary, event?: OpenEvent) => void;
  onPin: (session: SessionSummary) => void;
}) {
  const style = SOURCE_STYLE[session.source];
  const stamp = session.updated_at ?? session.created_at;
  const prefetch = usePrefetchChat(session.id, session.message_count);
  return (
    <SidebarMenuItem className="[contain-intrinsic-size:auto_52px] [content-visibility:auto]">
      {header && (
        <div className="px-2 pb-1 pt-3 text-[0.6562rem] font-semibold uppercase tracking-wider text-muted-foreground/70 first:pt-1">
          {header}
        </div>
      )}
          <SidebarMenuButton
            isActive={active}
            onClick={(event) => onOpen(session, event)}
            onAuxClick={(event) => {
              if (event.button === 1) onOpen(session, event);
            }}
            onDoubleClick={() => onPin(session)}
            {...prefetch}
            title={[
              session.title,
              `${style.label}${session.client ? ` via ${clientLabel(session.client)}` : ""}${session.models.length ? ` · ${session.models.join(", ")}` : ""}`,
              `${formatTokens(session.usage.output_tokens)} tokens generated`,
              session.cwd,
              formatDateTime(stamp),
              session.from_archive
                ? "The tool no longer has this chat; showing CCS's backup copy."
                : "",
            ]
              .filter(Boolean)
              .join("\n")}
            className={cn(
              "px-2.5 py-2",
              active
                ? "border-border bg-sidebar-accent"
                : "hover:bg-sidebar-accent/60",
            )}
          >
            <div className="flex min-w-0 items-center gap-2">
              <SourceIcon source={session.source} className="h-3.5 w-3.5" />
              <span className="min-w-0 flex-1 truncate text-[0.8125rem] font-medium leading-5 text-foreground">
                {session.title || "Untitled chat"}
              </span>
              {isActive(activityOf(session).state) ? (
                <RunStatus session={session} compact />
              ) : (
                <span className="shrink-0 text-[0.6875rem] tabular-nums text-muted-foreground">
                  {formatShortRelative(stamp)}
                </span>
              )}
            </div>
            <div className="mt-0.5 flex min-w-0 items-center gap-1.5 pl-[1.375rem] text-[0.6875rem] leading-4 text-muted-foreground">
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
                  {session.device}
                  <span aria-hidden="true">·</span>
                </span>
              )}
              {session.is_automated && (
                <span
                  className="inline-flex shrink-0 items-center gap-0.5"
                  title={`Started by ${session.automation || clientLabel(session.client)}, not typed in a chat app`}
                >
                  <Bot size={11} />
                  {session.automation || clientLabel(session.client)}
                  <span aria-hidden="true">·</span>
                </span>
              )}
              {session.from_archive && (
                <span
                  className="inline-flex shrink-0 items-center gap-0.5"
                  title="The tool no longer has this chat; CCS kept a copy"
                >
                  <ArchiveRestore size={11} />
                  Backup
                  <span aria-hidden="true">·</span>
                </span>
              )}
              {session.is_approval_review && (
                <span className="inline-flex shrink-0 items-center gap-0.5">
                  <ShieldCheck size={11} />
                  Review
                  <span aria-hidden="true">·</span>
                </span>
              )}
              {session.is_archived && (
                <span className="shrink-0">
                  Archived <span aria-hidden="true">·</span>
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
    <div className="p-4 text-[0.8125rem] text-muted-foreground">{children}</div>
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
          <div className="ml-[1.375rem] h-2.5 w-1/3 animate-pulse rounded bg-muted/70" />
        </div>
      ))}
    </div>
  );
}
