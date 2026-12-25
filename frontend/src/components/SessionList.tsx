import { memo, useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowDownWideNarrow,
  ChevronDown,
  FolderGit2,
  Laptop,
  Pin,
  PinOff,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { usePrefetchChat } from "@/lib/prefetch";
import { queries } from "@/lib/queries";
import type { DeltaMatches, DeviceStatus, SessionSummary } from "@/lib/types";
import { dateGroup, formatShortRelative } from "@/lib/format";
import { activityOf, isActive } from "@/lib/activity";
import { cn } from "@/lib/utils";
import { SourceIcon } from "./SourceIcon";
import { RunStatus } from "./RunStatus";
import { RunSpinner } from "./RunSpinner";
import { EndingMark, OriginMark, SourceMarks } from "./RunMarks";
import { ChatContextMenu } from "./ChatContextMenu";
import { SidebarContent, SidebarHeader, SidebarMenu, SidebarMenuItem } from "./ui/sidebar";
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

/** Modifier keys decide between this window and a new browser tab. */
export type OpenEvent = { ctrlKey?: boolean; metaKey?: boolean; button?: number };

/**
 * The chat list. Two short lines a chat: the title with when it was last
 * active (or what it is doing now), then its project and machine with marks
 * for who started it, how it ended and which tools it used. Everything else
 * (prompts, tokens, cost, folder) is one right-click away.
 */
export function SessionList({
  sessions,
  sources,
  onSourcesChange,
  filter,
  onFilterChange,
  activeId,
  loading,
  includeSubagents,
  onIncludeSubagentsChange,
  onOpen,
  canSortByLatest,
  onSortByLatest,
}: {
  sessions: SessionSummary[];
  sources: string[];
  onSourcesChange: (value: string[]) => void;
  filter: string;
  onFilterChange: (value: string) => void;
  activeId: string | null;
  loading: boolean;
  includeSubagents: boolean;
  onIncludeSubagentsChange: (value: boolean) => void;
  onOpen: (session: SessionSummary, event?: OpenEvent) => void;
  canSortByLatest: boolean;
  onSortByLatest: () => void;
}) {
  // Rows are memoized, so they get a stable handler that calls the latest prop.
  const handlers = useRef({ onOpen });
  handlers.current = { onOpen };
  const openRow = useCallback(
    (session: SessionSummary, event?: OpenEvent) => handlers.current.onOpen(session, event),
    [],
  );
  const { data: devices } = useQuery(queries.devices());
  const { data: delta } = useQuery(queries.delta());
  // "" is every machine; the local machine's chats carry device = null.
  const [device, setDevice] = useState("");
  // "" is every project (Delta's projects, matched by each chat's folder).
  const [project, setProject] = useState("");
  const [showAutomated, setShowAutomated] = useStoredFlag("ccsweb.showAutomated");
  const localName = devices?.find((d) => d.local)?.name ?? "This device";
  const automatedCount = useMemo(() => sessions.filter((s) => s.is_automated).length, [sessions]);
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
  const byId = useMemo(() => new Map(sessions.map((s) => [s.id, s])), [sessions]);
  const find = useCallback((id: string) => byId.get(id), [byId]);
  // Date headings only make sense while rows are in latest-activity order.
  const showGroups = !canSortByLatest && !filter.trim();
  const runningCount = visible.filter((s) => s.run_status === "running").length;
  const projectName = (s: SessionSummary) => {
    const link = delta?.sessions[s.id];
    return (link && delta?.projects[link.project]?.name) || s.project?.name || "";
  };

  return (
    <div className="flex h-full min-w-0 flex-col">
      <SidebarHeader className="gap-1.5 px-2 pb-1.5 pt-2">
        <div className="flex h-8 items-center gap-1.5 rounded-md border border-input bg-background pl-2 pr-0.5 focus-within:border-ring">
          <Search size={13} className="shrink-0 text-muted-foreground" />
          <input
            value={filter}
            onChange={(event) => onFilterChange(event.target.value)}
            placeholder={loading ? "Loading chats…" : `Filter ${visible.length.toLocaleString()} chats`}
            aria-label="Filter chats"
            className="min-w-0 flex-1 bg-transparent text-[0.8125rem] placeholder:text-muted-foreground focus:outline-none"
          />
          {filter && (
            <button
              type="button"
              onClick={() => onFilterChange("")}
              aria-label="Clear filter"
              className="rounded p-1 text-muted-foreground hover:text-foreground"
            >
              <X size={13} />
            </button>
          )}
          <FilterMenu
            sources={sources}
            onSourcesChange={onSourcesChange}
            includeSubagents={includeSubagents}
            onIncludeSubagentsChange={onIncludeSubagentsChange}
            showAutomated={showAutomated}
            onShowAutomatedChange={setShowAutomated}
            automatedCount={automatedCount}
          />
        </div>
        <div className="flex min-w-0 items-center gap-0.5">
          <PinnedSources value={sources} onChange={onSourcesChange} />
          {devices && devices.length > 1 && (
            <DeviceFilter devices={devices} value={device} onChange={setDevice} />
          )}
          {delta?.available && (
            <ProjectFilter delta={delta} sessions={sessions} value={project} onChange={setProject} />
          )}
        </div>
        {(runningCount > 0 || canSortByLatest) && (
          <div className="flex items-center justify-between gap-2 px-1 text-[0.6875rem] text-muted-foreground">
            {runningCount > 0 ? (
              <span className="inline-flex items-center gap-1.5 font-medium text-add">
                <RunSpinner size={11} active />
                {runningCount} running
              </span>
            ) : (
              <span />
            )}
            {canSortByLatest && (
              <button
                type="button"
                onClick={onSortByLatest}
                title="Newer activity arrived. Rows stay put until you re-sort."
                className="inline-flex items-center gap-1 rounded px-1 font-medium text-foreground hover:bg-accent"
              >
                <ArrowDownWideNarrow size={12} />
                Sort by latest
              </button>
            )}
          </div>
        )}
      </SidebarHeader>

      <SidebarContent>
        {loading && <ListSkeleton />}
        {!loading && visible.length === 0 && <Empty>No chats match.</Empty>}
        <ChatContextMenu find={find}>
          <SidebarMenu className="gap-0 px-1.5">
            {visible.map((session, index) => {
              const stamp = session.updated_at ?? session.created_at;
              const group = showGroups ? dateGroup(stamp) : null;
              const previous = visible[index - 1];
              const header =
                group &&
                (index === 0 || group !== dateGroup(previous.updated_at ?? previous.created_at))
                  ? group
                  : null;
              return (
                <SessionRow
                  key={session.id}
                  session={session}
                  project={projectName(session)}
                  header={header}
                  active={activeId === session.id}
                  onOpen={openRow}
                />
              );
            })}
          </SidebarMenu>
        </ChatContextMenu>
      </SidebarContent>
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

function usePins() {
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
    () => (available ?? []).slice().sort((a, b) => b.session_count - a.session_count),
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
    const next = pinned.includes(id) ? pinned.filter((p) => p !== id) : [...pinned, id];
    localStorage.setItem(PINNED_KEY, JSON.stringify(next));
    setStored(next);
  };
  return { sources, pinned, togglePin };
}

/** The pinned tools as one-click logo toggles; counts are in their tooltips. */
function PinnedSources({ value, onChange }: { value: string[]; onChange: (value: string[]) => void }) {
  const { sources, pinned } = usePins();
  const shown = sources.filter((s) => pinned.includes(s.id) || value.includes(s.id));
  const toggle = (id: string) =>
    onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  return (
    <div className="flex shrink-0 items-center" role="group" aria-label="Show only these tools">
      {shown.map((source) => {
        const selected = value.includes(source.id);
        return (
          <button
            key={source.id}
            type="button"
            onClick={() => toggle(source.id)}
            aria-pressed={selected}
            title={`${selected ? "Showing only" : "Show only"} ${source.display_name} (${source.session_count.toLocaleString()} chats)`}
            className={cn(
              "inline-flex h-6 w-6 items-center justify-center rounded-md transition-colors hover:bg-accent",
              selected && "bg-accent",
              value.length > 0 && !selected && "opacity-40",
            )}
          >
            <SourceIcon source={source.id} className="h-3.5 w-3.5" />
          </button>
        );
      })}
    </div>
  );
}

/** Every filter that is not one click away: all tools and pins, agent runs, scripts. */
function FilterMenu({
  sources: value,
  onSourcesChange,
  includeSubagents,
  onIncludeSubagentsChange,
  showAutomated,
  onShowAutomatedChange,
  automatedCount,
}: {
  sources: string[];
  onSourcesChange: (value: string[]) => void;
  includeSubagents: boolean;
  onIncludeSubagentsChange: (value: boolean) => void;
  showAutomated: boolean;
  onShowAutomatedChange: (value: boolean) => void;
  automatedCount: number;
}) {
  const { sources, pinned, togglePin } = usePins();
  const toggle = (id: string) =>
    onSourcesChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="Filters"
          title="Tools, agent runs and scripted runs"
          className={cn(
            "inline-flex h-7 items-center gap-0.5 rounded px-1.5 text-[0.6875rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground data-[state=open]:bg-accent",
            value.length > 0 && "text-foreground",
          )}
        >
          <SlidersHorizontal size={13} />
          {value.length > 0 && <span className="tabular-nums">{value.length}</span>}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel>Include</DropdownMenuLabel>
        <DropdownMenuCheckboxItem
          checked={includeSubagents}
          onCheckedChange={(checked) => onIncludeSubagentsChange(checked === true)}
        >
          <span className="flex-1">Agent runs</span>
        </DropdownMenuCheckboxItem>
        <DropdownMenuCheckboxItem
          checked={showAutomated}
          onCheckedChange={(checked) => onShowAutomatedChange(checked === true)}
          title="Chats started by scripts and apps (Cadence, claude -p, codex exec) rather than typed by you"
        >
          <span className="flex-1">Scripted runs</span>
          <span className="text-[0.6875rem] tabular-nums text-muted-foreground">
            {automatedCount.toLocaleString()}
          </span>
        </DropdownMenuCheckboxItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>Tools · pin to keep one click away</DropdownMenuLabel>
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
                {source.session_count.toLocaleString()}
              </span>
            </DropdownMenuCheckboxItem>
            <button
              type="button"
              onClick={() => togglePin(source.id)}
              aria-label={`${pinned.includes(source.id) ? "Unpin" : "Pin"} ${source.display_name}`}
              className={cn(
                "ml-0.5 rounded-md p-1.5 hover:bg-accent",
                pinned.includes(source.id) ? "text-foreground" : "text-muted-foreground/50",
              )}
            >
              {pinned.includes(source.id) ? <Pin size={12} /> : <PinOff size={12} />}
            </button>
          </div>
        ))}
        {value.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => onSourcesChange([])}>Show every tool</DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

const CHIP =
  "inline-flex h-6 min-w-0 items-center gap-1 rounded-md px-1.5 text-[0.6875rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground data-[state=open]:bg-accent";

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
          className={cn(CHIP, "flex-1 justify-start", value && "text-foreground")}
        >
          <FolderGit2 size={12} className="shrink-0" />
          <span className="truncate">{value ? name(value) : "All projects"}</span>
          <ChevronDown size={11} className="shrink-0" />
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
              <span className="text-[0.6875rem] tabular-nums text-muted-foreground">{count}</span>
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
          className={cn(CHIP, "max-w-[40%] shrink", value && "text-foreground")}
        >
          <Laptop size={12} className="shrink-0" />
          <span className="truncate">{value || "All machines"}</span>
          <ChevronDown size={11} className="shrink-0" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-56">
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
                {d.local && <span className="text-muted-foreground"> · this PC</span>}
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
 * One chat. Memoized: TanStack Query keeps unchanged sessions as the same
 * objects across refetches, so an update re-renders only the rows that
 * changed. Off-screen rows skip layout and paint (`content-visibility`).
 */
const SessionRow = memo(function SessionRow({
  session,
  project,
  header,
  active,
  onOpen,
}: {
  session: SessionSummary;
  project: string;
  header: string | null;
  active: boolean;
  onOpen: (session: SessionSummary, event?: OpenEvent) => void;
}) {
  const stamp = session.updated_at ?? session.created_at;
  const prefetch = usePrefetchChat(session.id, session.message_count);
  const busy = isActive(activityOf(session).state);
  return (
    <SidebarMenuItem className="[contain-intrinsic-size:auto_3rem] [content-visibility:auto]">
      {header && (
        <div className="px-2 pb-0.5 pt-2.5 text-[0.625rem] font-semibold uppercase tracking-wider text-muted-foreground/70 first:pt-1">
          {header}
        </div>
      )}
      <button
        type="button"
        data-chat-id={session.id}
        aria-current={active ? "true" : undefined}
        onClick={(event) => onOpen(session, event)}
        onAuxClick={(event) => {
          if (event.button === 1) onOpen(session, event);
        }}
        {...prefetch}
        className={cn(
          "block w-full rounded-md px-2 py-1.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          active ? "bg-sidebar-accent" : "hover:bg-sidebar-accent/60",
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <OriginMark session={session} />
          <span
            className={cn(
              "min-w-0 flex-1 truncate text-[0.8125rem] leading-5",
              active ? "font-medium text-foreground" : "text-foreground/90",
            )}
          >
            {session.title || "Untitled chat"}
          </span>
          {busy ? (
            <RunStatus session={session} compact />
          ) : (
            <span className="shrink-0 text-[0.6875rem] tabular-nums text-muted-foreground">
              {formatShortRelative(stamp)}
            </span>
          )}
        </span>
        <span className="mt-px flex min-w-0 items-center gap-1.5 text-[0.6875rem] leading-4 text-muted-foreground">
          <span className="min-w-0 truncate" title={session.cwd}>
            {project || session.automation || "No project"}
          </span>
          {session.device && <span className="shrink-0 text-muted-foreground/70">· {session.device}</span>}
          <span className="ml-auto flex shrink-0 items-center gap-1.5">
            <EndingMark ending={session.ending} />
            {session.subagent_count > 0 && (
              <span className="tabular-nums" title={`${session.subagent_count} agent runs`}>
                +{session.subagent_count}
              </span>
            )}
            <SourceMarks session={session} />
          </span>
        </span>
      </button>
    </SidebarMenuItem>
  );
});

function Empty({ children }: { children: ReactNode }) {
  return <div className="p-4 text-[0.8125rem] text-muted-foreground">{children}</div>;
}

function ListSkeleton() {
  return (
    <div className="space-y-1 p-2" aria-busy="true" aria-label="Loading chats">
      {Array.from({ length: 10 }, (_, index) => (
        <div key={index} className="space-y-1.5 rounded-md px-2 py-1.5">
          <div
            className="h-3 animate-pulse rounded bg-muted"
            style={{ width: `${55 + ((index * 17) % 35)}%` }}
          />
          <div className="h-2.5 w-1/3 animate-pulse rounded bg-muted/70" />
        </div>
      ))}
    </div>
  );
}
