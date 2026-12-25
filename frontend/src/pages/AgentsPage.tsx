import { useMemo, useState } from "react";
import { Link, useParams } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Maximize2, Minimize2, Search, Workflow } from "lucide-react";
import { queries } from "@/lib/queries";
import { useOpenChat } from "@/lib/navigation";
import { branch, foldedScale, formatSpan, laneRows, packRows, spanOf, type Lane } from "@/lib/lanes";
import type { AgentRun, FamilyNode, SourceId } from "@/lib/types";
import { formatDateTime, formatShortRelative, formatWhen, parseTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";
import { SourceIcon } from "@/components/SourceIcon";
import { Empty, Page, Panel } from "@/components/Page";
import { ChartCard, Segmented, seriesColor } from "@/components/charts/Charts";
import { RANGES } from "./StatsPage";

/** Kinds keep fixed palette slots, in the validated order. */
const KIND: Record<FamilyNode["kind"], { slot: number; label: string; plural: string }> = {
  root: { slot: 0, label: "Started it", plural: "root" },
  subagent: { slot: 1, label: "Subagent", plural: "subagents" },
  delegate: { slot: 2, label: "Delegated task", plural: "delegations" },
  review: { slot: 3, label: "Approval review", plural: "reviews" },
  fork: { slot: 4, label: "Fork", plural: "forks" },
};

const SOURCES = new Set(["claude", "codex", "gemini", "opencode", "kilocode"]);
const isSource = (s: string): s is SourceId => SOURCES.has(s);
const time = (iso: string | null) => (iso ? parseTimestamp(iso).getTime() : null);

function kindSummary(run: AgentRun) {
  return (Object.keys(KIND) as FamilyNode["kind"][])
    .filter((k) => run.by_kind[k])
    .map((k) => `${run.by_kind[k]} ${run.by_kind[k] === 1 ? KIND[k].label.toLowerCase() : KIND[k].plural}`)
    .join(" · ");
}

/** `/agents`: every chat that started other agents, and each automation. */
export function AgentsPage() {
  const [days, setDays] = useState(30);
  const [filter, setFilter] = useState("");
  const [source, setSource] = useState("all");
  const { data, isLoading } = useQuery(queries.agentRuns(days));

  const sources = useMemo(() => {
    const seen = new Set<string>();
    for (const run of data?.runs ?? []) for (const s of Object.keys(run.sources)) seen.add(s);
    return [...seen].filter(isSource);
  }, [data]);
  const runs = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return (data?.runs ?? []).filter(
      (run) =>
        (source === "all" || run.sources[source]) &&
        (!needle ||
          run.root.title.toLowerCase().includes(needle) ||
          Object.keys(run.models).some((m) => m.toLowerCase().includes(needle)) ||
          (run.root.device ?? "").toLowerCase().includes(needle)),
    );
  }, [data, filter, source]);
  const now = Date.now();
  const windowStart = now - days * 86_400_000;

  return (
    <Page
      wide
      title="Agents"
      subtitle="Chats that started other agents: subagents, tasks delegated through T3 Code, reviews and forks."
      actions={<Segmented label="Range" value={days} options={RANGES} onChange={setDays} />}
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label className="flex h-8 items-center gap-2 rounded-md border border-border px-2 text-[0.8125rem]">
          <Search size={14} className="text-muted-foreground" />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Title, model or machine"
            className="w-48 bg-transparent outline-none placeholder:text-muted-foreground"
          />
        </label>
        {sources.length > 1 && (
          <Segmented
            label="Tool"
            value={source}
            options={[{ value: "all", label: "All tools" }, ...sources.map((s) => ({ value: s, label: s }))]}
            onChange={setSource}
          />
        )}
        <span className="ml-auto text-xs text-muted-foreground">
          {runs.length} runs · {runs.reduce((n, r) => n + r.agents, 0).toLocaleString()} agents
        </span>
      </div>

      <div className="rounded-[0.625rem] border border-border bg-card">
        {runs.map((run) => {
          const start = time(run.started_at) ?? windowStart;
          const end = time(run.ended_at) ?? start;
          const left = Math.max(0, (start - windowStart) / (now - windowStart));
          const right = Math.min(1, (end - windowStart) / (now - windowStart));
          return (
            <Link
              key={run.root.id}
              to="/agents/$chatId"
              params={{ chatId: run.root.id }}
              className="flex items-center gap-3 border-b border-border px-3 py-2 last:border-b-0 hover:bg-accent"
            >
              {isSource(run.root.source) ? (
                <SourceIcon source={run.root.source} className="h-4 w-4 shrink-0" />
              ) : (
                <Workflow size={16} className="shrink-0 text-muted-foreground" />
              )}
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2">
                  <span className="truncate text-[0.8125rem] font-medium">{run.root.title || run.root.id}</span>
                  {run.running > 0 && (
                    <span className="inline-flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
                      <span className="ccs-working-dot h-1.5 w-1.5 rounded-full bg-add" aria-hidden />
                      {run.running} running
                    </span>
                  )}
                </span>
                <span className="block truncate text-xs text-muted-foreground">
                  {[kindSummary(run), Object.keys(run.models).slice(0, 3).join(", "), run.root.device]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </span>
              {/* Where the run sits in the range, so parallel and long runs stand out. */}
              <span className="relative hidden h-2 w-40 shrink-0 rounded-full bg-muted md:block" aria-hidden>
                <span
                  className="absolute inset-y-0 rounded-full"
                  style={{
                    left: `${left * 100}%`,
                    width: `max(0.25rem, ${(right - left) * 100}%)`,
                    background: seriesColor(0),
                  }}
                />
              </span>
              <span className="w-12 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                {formatShortRelative(run.ended_at)}
              </span>
            </Link>
          );
        })}
        {!runs.length && <Empty>{isLoading ? "Loading…" : "No agent runs in this range."}</Empty>}
      </div>

      {!!data?.automations.length && (
        <Panel title="Automations" className="mt-4">
          <div className="space-y-3 px-1">
            {data.automations.map((lane) => (
              <div key={lane.name}>
                <p className="text-[0.8125rem]">
                  <span className="font-medium">{lane.name}</span>
                  <span className="text-muted-foreground">
                    {" "}
                    · {lane.chats} chats · last {formatShortRelative(lane.last_at)}
                  </span>
                </p>
                <AutomationStrip lane={lane.recent} />
              </div>
            ))}
          </div>
        </Panel>
      )}
    </Page>
  );
}

function AutomationStrip({ lane }: { lane: { id: string; title: string; at: string; source: SourceId }[] }) {
  const openChat = useOpenChat();
  return (
    <div className="mt-1 flex flex-wrap gap-1.5">
      {lane.map((chat) => (
        <button
          key={chat.id}
          type="button"
          onClick={(event) => openChat(chat, { event })}
          className="inline-flex max-w-64 items-center gap-1.5 rounded-md border border-border px-2 py-0.5 text-xs hover:bg-accent"
          title={formatDateTime(chat.at)}
        >
          <SourceIcon source={chat.source} className="h-3 w-3 shrink-0" />
          <span className="truncate">{chat.title || chat.id}</span>
        </button>
      ))}
    </div>
  );
}

// --- One family as swimlanes --------------------------------------------------

/** `/agents/$chatId`: one family, the tree as lane labels and time across. */
export function AgentRunPage() {
  const { chatId } = useParams({ from: "/agents/$chatId" });
  const { data, error } = useQuery(queries.family(chatId));
  const openChat = useOpenChat();
  const [focus, setFocus] = useState<string | null>(null);
  const [scale, setScale] = useState<"auto" | "folded" | "linear">("auto");
  const [view, setView] = useState<"packed" | "tree">("packed");
  const all = useMemo(() => (data ? laneRows(data.nodes, data.root) : []), [data]);
  const lanes = focus ? branch(all, focus) : all;
  const span = spanOf(lanes);
  const root = all[0]?.node;
  // Long runs work in bursts; fold the idle time unless the reader asks for real time.
  const folded = scale === "folded" || (scale === "auto" && !!span && span[1] - span[0] > 6 * 3600e3);
  const counts = useMemo(() => {
    const c: Partial<Record<FamilyNode["kind"], number>> = {};
    for (const lane of all) c[lane.node.kind] = (c[lane.node.kind] ?? 0) + 1;
    return c;
  }, [all]);

  if (error) return <Page title="Agents"><Empty>Could not load this family.</Empty></Page>;
  return (
    <Page
      wide
      title={root?.title || "Agents"}
      subtitle={
        root && (
          <>
            {all.length - 1} agents
            {span && ` over ${formatSpan(span[1] - span[0])}`}
            {root.device && ` · ${root.device}`}
          </>
        )
      }
      actions={
        root?.listed && (
          <button
            type="button"
            onClick={(event) => openChat({ id: root.id, title: root.title, source: root.source as SourceId }, { event })}
            className="inline-flex h-8 items-center gap-1 rounded-md border border-border px-2.5 text-xs hover:bg-accent"
          >
            Open chat <ExternalLink size={13} />
          </button>
        )
      }
    >
      <ChartCard
        title={focus ? `Branch: ${lanes[0]?.node.title || focus}` : "Who ran when"}
        subtitle={
          (view === "packed"
            ? "Runs share a row when they don't overlap."
            : "One row per agent, in tree order.") +
          (folded ? " Idle stretches over 30 minutes are folded into dashed breaks." : "")
        }
        actions={
          <>
            {focus && (
              <button
                type="button"
                onClick={() => setFocus(null)}
                className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2 text-xs hover:bg-accent"
              >
                <Minimize2 size={12} /> Whole family
              </button>
            )}
            <Segmented
              label="Layout"
              value={view}
              options={[
                { value: "packed", label: "Packed" },
                { value: "tree", label: "Tree" },
              ]}
              onChange={setView}
            />
            <Segmented
              label="Time axis"
              value={folded ? "folded" : "linear"}
              options={[
                { value: "folded", label: "Idle folded" },
                { value: "linear", label: "Real time" },
              ]}
              onChange={setScale}
            />
          </>
        }
        table={<LaneTable lanes={lanes} />}
      >
        <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {(Object.keys(KIND) as FamilyNode["kind"][])
            .filter((k) => counts[k])
            .map((k) => (
              <li key={k} className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm" style={{ background: seriesColor(KIND[k].slot) }} />
                {KIND[k].label}
                <span className="tabular-nums text-muted-foreground">{counts[k]}</span>
              </li>
            ))}
        </ul>
        {span ? (
          <Swimlanes
            lanes={lanes}
            span={span}
            folded={folded}
            packed={view === "packed"}
            onOpen={(node, event) =>
              node.listed && openChat({ id: node.id, title: node.title, source: node.source as SourceId }, { event })
            }
            onFocus={setFocus}
          />
        ) : (
          <Empty>{data ? "No times recorded for these agents." : "Loading…"}</Empty>
        )}
      </ChartCard>
    </Page>
  );
}

const TICK_STEPS = [60e3, 5 * 60e3, 15 * 60e3, 30 * 60e3, 3600e3, 3 * 3600e3, 6 * 3600e3, 12 * 3600e3, 86400e3, 2 * 86400e3, 7 * 86400e3];

function ticks([lo, hi]: [number, number]) {
  const step = TICK_STEPS.find((s) => (hi - lo) / s <= 7) ?? TICK_STEPS[TICK_STEPS.length - 1];
  const offset = new Date().getTimezoneOffset() * 60e3;
  const first = Math.ceil((lo - offset) / step) * step + offset;
  const out: number[] = [];
  for (let t = first; t <= hi; t += step) out.push(t);
  const daily = step >= 86400e3;
  const fmt = new Intl.DateTimeFormat(undefined, daily ? { month: "short", day: "numeric" } : { hour: "2-digit", minute: "2-digit" });
  return out.map((t) => ({ t, label: fmt.format(t) }));
}

const BURST = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

function Swimlanes({
  lanes,
  span,
  folded,
  packed,
  onOpen,
  onFocus,
}: {
  lanes: Lane[];
  span: [number, number];
  folded: boolean;
  packed: boolean;
  onOpen: (node: FamilyNode, event: React.MouseEvent) => void;
  onFocus: (id: string) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const [lo, hi] = span;
  const { x, marks, breaks } = useMemo(() => {
    if (!folded) {
      const linear = (t: number) => ((t - lo) / (hi - lo)) * 100;
      return { x: linear, marks: ticks(span).map((m) => ({ at: linear(m.t), label: m.label })), breaks: [] as number[] };
    }
    const scale = foldedScale(lanes);
    const marks: { at: number; label: string }[] = [];
    for (const seg of scale.segments)
      // Labels start at their burst; one too near the right edge would overflow.
      if ((!marks.length || seg.left - marks[marks.length - 1].at > 12) && seg.left < 86)
        marks.push({ at: seg.left, label: BURST.format(seg.start) });
    const breaks = scale.segments
      .slice(1)
      .map((seg, i) => (scale.segments[i].left + scale.segments[i].width + seg.left) / 2);
    return { x: scale.x, marks, breaks };
  }, [folded, lanes, lo, hi, span]);
  if (packed)
    return (
      <PackedLanes lanes={lanes} x={x} marks={marks} breaks={breaks} folded={folded} onOpen={onOpen} onFocus={onFocus} />
    );
  return (
    <div className="text-xs">
      <div className="flex">
        <div className="w-60 shrink-0" />
        <div className="relative h-5 min-w-0 flex-1 border-b border-[var(--chart-axis)]">
          {marks.map((m) => (
            <span
              key={m.at}
              className={cn(
                "absolute whitespace-nowrap text-[0.6875rem] text-muted-foreground",
                !folded && "-translate-x-1/2",
              )}
              style={{ left: `${m.at}%` }}
            >
              {m.label}
            </span>
          ))}
        </div>
      </div>
      <div className="relative">
        {lanes.map((lane, i) => {
          const start = lane.start ?? lo;
          const end = lane.end ?? start;
          const left = x(start);
          const width = Math.max(0.3, x(end) - left);
          const { node } = lane;
          return (
            <div
              key={node.id}
              className={cn("group flex h-5 items-center", hover === i && "bg-accent/60")}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
            >
              <div className="flex w-60 shrink-0 items-center gap-1.5 pr-2" style={{ paddingLeft: `${Math.min(lane.depth, 6) * 0.625}rem` }}>
                {isSource(node.source) ? (
                  <SourceIcon source={node.source} className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <Workflow size={13} className="shrink-0 text-muted-foreground" />
                )}
                <button
                  type="button"
                  disabled={!node.listed}
                  onClick={(event) => onOpen(node, event)}
                  className={cn("min-w-0 flex-1 truncate text-left", node.listed ? "hover:underline" : "text-muted-foreground")}
                  title={node.listed ? "Open this chat" : "Not in CCS's history"}
                >
                  {node.title || node.id}
                </button>
                {lane.descendants > 0 && (
                  <button
                    type="button"
                    onClick={() => onFocus(node.id)}
                    className="invisible shrink-0 text-muted-foreground hover:text-foreground group-hover:visible"
                    aria-label={`Show only ${node.title || "this agent"} and its agents`}
                    title="Show this branch only"
                  >
                    <Maximize2 size={12} />
                  </button>
                )}
              </div>
              <div className="relative h-full min-w-0 flex-1">
                {marks.map((m) => (
                  <span key={m.at} className="absolute inset-y-0 w-px bg-[var(--chart-grid)]" style={{ left: `${m.at}%` }} />
                ))}
                {/* A folded idle stretch: a dashed break, not a gridline. */}
                {breaks.map((at) => (
                  <span key={`b${at}`} className="absolute inset-y-0 border-l border-dashed border-[var(--chart-axis)]" style={{ left: `${at}%` }} />
                ))}
                <span
                  className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-[3px]"
                  style={{ left: `${left}%`, width: `max(0.25rem, ${width}%)`, background: seriesColor(KIND[node.kind].slot) }}
                />
                {node.status === "running" && (
                  <span className="ccs-working-dot absolute top-1/2 h-2 w-2 -translate-y-1/2 rounded-full bg-add" style={{ left: `calc(${left + width}% + 0.25rem)` }} />
                )}
                {hover === i && (
                  <div
                    className="pointer-events-none absolute top-5 z-10 min-w-52 rounded-md border border-border bg-popover px-2.5 py-1.5 shadow-lg"
                    style={left > 55 ? { right: `${100 - left - width}%` } : { left: `${left}%` }}
                  >
                    <p className="font-medium">{node.title || node.id}</p>
                    <p className="text-muted-foreground">
                      {[KIND[node.kind].label, node.model, node.status, node.device].filter(Boolean).join(" · ")}
                    </p>
                    <p className="text-muted-foreground">
                      {formatDateTime(node.started_at)}
                      {lane.start != null && lane.end != null && ` · ${formatSpan(lane.end - lane.start)}`}
                    </p>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/**
 * The whole family at once: the root as a band on top, then every other run
 * packed into as few rows as fit, labelled inside its bar when there is room.
 * Hover names a run; click opens it; Shift-click shows its branch only.
 */
function PackedLanes({
  lanes,
  x,
  marks,
  breaks,
  folded,
  onOpen,
  onFocus,
}: {
  lanes: Lane[];
  x: (t: number) => number;
  marks: { at: number; label: string }[];
  breaks: number[];
  folded: boolean;
  onOpen: (node: FamilyNode, event: React.MouseEvent) => void;
  onFocus: (id: string) => void;
}) {
  const [hover, setHover] = useState<{ lane: Lane; left: number; row: number } | null>(null);
  const [root, ...rest] = lanes;
  const rows = useMemo(() => packRows(rest, x), [rest, x]);
  const all = root ? [[root], ...rows] : rows;
  const ROW = 1.25; // rem
  return (
    <div className="text-xs">
      <div className="relative h-5 border-b border-[var(--chart-axis)]">
        {marks.map((m) => (
          <span
            key={m.at}
            className={cn("absolute whitespace-nowrap text-[0.6875rem] text-muted-foreground", !folded && "-translate-x-1/2")}
            style={{ left: `${m.at}%` }}
          >
            {m.label}
          </span>
        ))}
      </div>
      <div className="relative" style={{ height: `${all.length * ROW + 0.25}rem` }} onMouseLeave={() => setHover(null)}>
        {marks.map((m) => (
          <span key={m.at} className="absolute inset-y-0 w-px bg-[var(--chart-grid)]" style={{ left: `${m.at}%` }} />
        ))}
        {breaks.map((at) => (
          <span key={`b${at}`} className="absolute inset-y-0 border-l border-dashed border-[var(--chart-axis)]" style={{ left: `${at}%` }} />
        ))}
        {all.map((row, r) =>
          row.map((lane) => {
            const start = lane.start!;
            const left = x(start);
            const width = Math.max(0.3, x(lane.end ?? start) - left);
            const { node } = lane;
            const isRoot = r === 0 && lane === root;
            return (
              <button
                key={node.id}
                type="button"
                onClick={(event) => (event.shiftKey ? onFocus(node.id) : onOpen(node, event))}
                onMouseEnter={() => setHover({ lane, left, row: r })}
                className={cn(
                  "absolute flex items-center overflow-hidden rounded-[3px] px-1 text-left text-[0.625rem] leading-none text-white/95 hover:brightness-110",
                  isRoot && "opacity-60",
                  !node.listed && "cursor-default",
                )}
                style={{
                  top: `${r * ROW + 0.2}rem`,
                  height: `${ROW - 0.3}rem`,
                  left: `${left}%`,
                  width: `max(0.25rem, ${width}%)`,
                  background: seriesColor(KIND[node.kind].slot),
                }}
                aria-label={node.title || node.id}
              >
                {width > 6 && <span className="truncate">{node.title || node.id}</span>}
                {node.status === "running" && <span className="ccs-working-dot ml-auto shrink-0" />}
              </button>
            );
          }),
        )}
        {hover && (
          <div
            className="pointer-events-none absolute z-10 min-w-52 max-w-80 rounded-md border border-border bg-popover px-2.5 py-1.5 shadow-lg"
            style={{
              top: `${(hover.row + 1) * ROW + 0.2}rem`,
              ...(hover.left > 55 ? { right: `${100 - hover.left}%` } : { left: `${hover.left}%` }),
            }}
          >
            <p className="flex items-center gap-1.5 font-medium">
              {isSource(hover.lane.node.source) && (
                <SourceIcon source={hover.lane.node.source} className="h-3 w-3" />
              )}
              {hover.lane.node.title || hover.lane.node.id}
            </p>
            <p className="text-muted-foreground">
              {[KIND[hover.lane.node.kind].label, hover.lane.node.model, hover.lane.node.status, hover.lane.node.device]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p className="text-muted-foreground">
              {formatWhen(hover.lane.node.started_at)}
              {hover.lane.start != null && hover.lane.end != null && ` · ${formatSpan(hover.lane.end - hover.lane.start)}`}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function LaneTable({ lanes }: { lanes: Lane[] }) {
  return (
    <div className="max-h-[32rem] overflow-auto rounded-md border border-border">
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-card text-muted-foreground">
          <tr>
            {["Agent", "Kind", "Model", "Status", "Started", "Ran for"].map((h) => (
              <th key={h} className="px-2 py-1.5 text-left font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lanes.map((lane) => (
            <tr key={lane.node.id} className="border-t border-border">
              <td className="max-w-72 truncate px-2 py-1" style={{ paddingLeft: `${0.5 + Math.min(lane.depth, 6) * 0.75}rem` }}>
                {lane.node.title || lane.node.id}
              </td>
              <td className="px-2 py-1">{KIND[lane.node.kind].label}</td>
              <td className="px-2 py-1">{lane.node.model}</td>
              <td className="px-2 py-1">{lane.node.status}</td>
              <td className="px-2 py-1 tabular-nums">{formatDateTime(lane.node.started_at)}</td>
              <td className="px-2 py-1 tabular-nums">
                {lane.start != null && lane.end != null ? formatSpan(lane.end - lane.start) : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
