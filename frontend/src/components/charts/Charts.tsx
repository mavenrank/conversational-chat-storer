/**
 * Small in-house SVG charts: stacked bars over time, a calendar heatmap, rank
 * bars and stat tiles. They follow the dataviz rules the rest of the app
 * shares: palette slots from the server (colour follows the series, never its
 * rank), 2px surface gaps between fills, 4px rounded data ends anchored to
 * the baseline, recessive grid, a hover tooltip on every mark, a legend for
 * two or more series, and a table view for every chart.
 */

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowDownRight, ArrowRight, ArrowUpRight, BarChart3, Table2 } from "lucide-react";
import type { DayTotals, Series, StatsMetric } from "@/lib/types";
import { cn } from "@/lib/utils";
import { formatMetric, heatLevels, labelEvery, longDay, niceTicks, parseDay, shortDay } from "./scale";

export const seriesColor = (slot: number) => `var(--series-${(slot % 8) + 1})`;

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setSize({ width: el.clientWidth, height: el.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

/** A titled surface with a Chart / Table switch. */
export function ChartCard({
  title,
  subtitle,
  actions,
  table,
  children,
  className,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  table?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className={cn("rounded-[0.625rem] border border-border bg-card p-4", className)}>
      <header className="mb-3 flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-[0.8125rem] font-semibold">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-muted-foreground">{subtitle}</p>}
        </div>
        {actions}
        {table && (
          <div className="flex rounded-md border border-border p-0.5" role="group" aria-label="View">
            <IconToggle on={!asTable} onClick={() => setAsTable(false)} label="Chart">
              <BarChart3 size={13} />
            </IconToggle>
            <IconToggle on={asTable} onClick={() => setAsTable(true)} label="Table">
              <Table2 size={13} />
            </IconToggle>
          </div>
        )}
      </header>
      {asTable && table ? table : children}
    </section>
  );
}

function IconToggle({
  on,
  onClick,
  label,
  children,
}: {
  on: boolean;
  onClick: () => void;
  label: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={label}
      title={label}
      onClick={onClick}
      className={cn(
        "grid h-6 w-6 place-items-center rounded text-muted-foreground hover:text-foreground",
        on && "bg-accent text-foreground",
      )}
    >
      {children}
    </button>
  );
}

/** Segmented control for a small set of choices. */
export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div className="flex rounded-md border border-border p-0.5" role="radiogroup" aria-label={label}>
      {options.map((option) => (
        <button
          key={String(option.value)}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          onClick={() => onChange(option.value)}
          className={cn(
            "h-6 rounded px-2 text-xs text-muted-foreground hover:text-foreground",
            option.value === value && "bg-accent font-medium text-foreground",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

// --- Stacked bars over time -------------------------------------------------

const M = { top: 8, right: 4, bottom: 22, left: 44 };
const GAP = 2;

export function StackedBars({
  buckets,
  series,
  metric,
  bucket,
  className,
}: {
  buckets: string[];
  series: Series[];
  metric: StatsMetric;
  bucket: "day" | "week";
  className?: string;
}) {
  const [ref, { width, height }] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  // Slot order bottom to top, the same order as the legend.
  const stack = [...series].sort((a, b) => a.slot - b.slot);
  const totals = buckets.map((_, i) => stack.reduce((sum, s) => sum + (s.values[i] ?? 0), 0));
  const ticks = niceTicks(Math.max(...totals, 0));
  const top = ticks[ticks.length - 1] || 1;
  const plotW = Math.max(0, width - M.left - M.right);
  const plotH = Math.max(0, height - M.top - M.bottom);
  const band = buckets.length ? plotW / buckets.length : 0;
  const barW = Math.max(1, band - Math.max(GAP, band * 0.22));
  const y = (v: number) => M.top + plotH - (v / top) * plotH;
  const every = labelEvery(buckets.length, plotW);

  return (
    <div ref={ref} className={cn("relative h-56 w-full", className)}>
      {width > 0 && (
        <svg width={width} height={height} className="block overflow-visible" role="img" aria-label="Bar chart; use the table view for exact values">
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={M.left}
                x2={width - M.right}
                y1={y(t)}
                y2={y(t)}
                stroke={t === 0 ? "var(--chart-axis)" : "var(--chart-grid)"}
                strokeWidth={1}
              />
              <text
                x={M.left - 6}
                y={y(t)}
                dy="0.32em"
                textAnchor="end"
                className="fill-muted-foreground text-[0.6875rem] tabular-nums"
              >
                {formatMetric(metric, t)}
              </text>
            </g>
          ))}
          {buckets.map((day, i) => {
            const x = M.left + i * band + (band - barW) / 2;
            let base = 0;
            const visible = stack.filter((s) => (s.values[i] ?? 0) > 0);
            return (
              <g key={day} opacity={hover == null || hover === i ? 1 : 0.55}>
                {visible.map((s, k) => {
                  const v = s.values[i];
                  const y0 = y(base);
                  const y1 = y(base + v);
                  base += v;
                  const isTop = k === visible.length - 1;
                  // A 2px surface gap above each segment except the top one.
                  const h = Math.max(0, y0 - y1 - (isTop ? 0 : GAP));
                  if (h <= 0) return null;
                  const r = isTop ? Math.min(4, barW / 2, h) : 0;
                  return <path key={s.key} d={barPath(x, y0 - h, barW, h, r)} fill={seriesColor(s.slot)} />;
                })}
              </g>
            );
          })}
          {buckets.map((day, i) =>
            i % every === 0 ? (
              <text
                key={day}
                x={M.left + i * band + band / 2}
                y={height - 6}
                textAnchor="middle"
                className="fill-muted-foreground text-[0.6875rem]"
              >
                {shortDay(day)}
              </text>
            ) : null,
          )}
          {/* Hit targets: the whole column, wider than the bar. */}
          {buckets.map((day, i) => (
            <rect
              key={day}
              x={M.left + i * band}
              y={M.top}
              width={band}
              height={plotH}
              fill="transparent"
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
            />
          ))}
        </svg>
      )}
      {hover != null && width > 0 && (
        <Tooltip
          x={M.left + hover * band + band / 2}
          width={width}
          title={longDay(buckets[hover], bucket)}
          rows={stack
            .filter((s) => (s.values[hover] ?? 0) > 0)
            .reverse()
            .map((s) => ({ color: seriesColor(s.slot), label: s.label, value: formatMetric(metric, s.values[hover]) }))}
          total={stack.length > 1 ? formatMetric(metric, totals[hover]) : undefined}
        />
      )}
    </div>
  );
}

/** A bar with only its top corners rounded, so it stays anchored to the baseline. */
function barPath(x: number, y: number, w: number, h: number, r: number) {
  if (r <= 0) return `M${x},${y}h${w}v${h}h${-w}Z`;
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function Tooltip({
  x,
  width,
  title,
  rows,
  total,
}: {
  x: number;
  width: number;
  title: string;
  rows: { color: string; label: string; value: string }[];
  total?: string;
}) {
  const left = x > width / 2;
  return (
    <div
      className="pointer-events-none absolute top-0 z-10 min-w-40 max-w-64 rounded-md border border-border bg-popover px-2.5 py-2 text-xs shadow-lg"
      style={left ? { right: width - x + 10 } : { left: x + 10 }}
    >
      <p className="mb-1 font-medium">{title}</p>
      {rows.length === 0 && <p className="text-muted-foreground">Nothing</p>}
      {rows.map((row) => (
        <div key={row.label} className="flex items-center gap-2">
          <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: row.color }} />
          <span className="min-w-0 flex-1 truncate text-muted-foreground">{row.label}</span>
          <span className="tabular-nums">{row.value}</span>
        </div>
      ))}
      {total && (
        <div className="mt-1 flex justify-between border-t border-border pt-1">
          <span className="text-muted-foreground">Total</span>
          <span className="font-medium tabular-nums">{total}</span>
        </div>
      )}
    </div>
  );
}

/** Legend that also hides and shows series; colours never move. */
export function Legend({
  series,
  metric,
  hidden,
  onToggle,
}: {
  series: Series[];
  metric: StatsMetric;
  hidden: Set<string>;
  onToggle: (key: string) => void;
}) {
  // Series with nothing in range keep their colour but leave the legend.
  const present = series.filter((s) => s.total > 0);
  if (present.length < 2) return null;
  return (
    <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs">
      {present
        .sort((a, b) => a.slot - b.slot)
        .map((s) => (
          <li key={s.key}>
            <button
              type="button"
              onClick={() => onToggle(s.key)}
              aria-pressed={!hidden.has(s.key)}
              title={s.members?.join(", ")}
              className={cn("inline-flex items-center gap-1.5", hidden.has(s.key) && "opacity-40")}
            >
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: seriesColor(s.slot) }} />
              <span>{s.label}</span>
              <span className="tabular-nums text-muted-foreground">{formatMetric(metric, s.total)}</span>
            </button>
          </li>
        ))}
    </ul>
  );
}

export function SeriesTable({
  buckets,
  series,
  metric,
  bucket,
}: {
  buckets: string[];
  series: Series[];
  metric: StatsMetric;
  bucket: "day" | "week";
}) {
  const ordered = [...series].sort((a, b) => a.slot - b.slot);
  return (
    <div className="max-h-72 overflow-auto rounded-md border border-border">
      <table className="w-full text-xs tabular-nums">
        <thead className="sticky top-0 bg-card text-muted-foreground">
          <tr>
            <th className="px-2 py-1.5 text-left font-medium">{bucket === "week" ? "Week of" : "Day"}</th>
            {ordered.map((s) => (
              <th key={s.key} className="px-2 py-1.5 text-right font-medium">
                {s.label}
              </th>
            ))}
            {ordered.length > 1 && <th className="px-2 py-1.5 text-right font-medium">Total</th>}
          </tr>
        </thead>
        <tbody>
          {buckets
            .map((day, i) => ({ day, i }))
            .reverse()
            .map(({ day, i }) => (
              <tr key={day} className="border-t border-border">
                <td className="px-2 py-1">{shortDay(day)}</td>
                {ordered.map((s) => (
                  <td key={s.key} className="px-2 py-1 text-right">
                    {formatMetric(metric, s.values[i] ?? 0)}
                  </td>
                ))}
                {ordered.length > 1 && (
                  <td className="px-2 py-1 text-right font-medium">
                    {formatMetric(
                      metric,
                      ordered.reduce((sum, s) => sum + (s.values[i] ?? 0), 0),
                    )}
                  </td>
                )}
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  );
}

// --- Rank bars ----------------------------------------------------------------

export function RankBars({
  rows,
  format,
  onSelect,
}: {
  rows: { key: string; label: ReactNode; value: number; slot?: number; title?: string }[];
  format: (value: number) => string;
  onSelect?: (key: string) => void;
}) {
  const max = Math.max(...rows.map((r) => r.value), 0) || 1;
  return (
    <ul className="space-y-1.5">
      {rows.map((row) => {
        const body = (
          <>
            <span className="w-36 shrink-0 truncate text-left text-xs" title={row.title}>
              {row.label}
            </span>
            <span className="relative h-3 min-w-0 flex-1">
              <span
                className="absolute inset-y-0 left-0 rounded-r-[4px]"
                style={{
                  width: `${Math.max(1, (row.value / max) * 100)}%`,
                  background: seriesColor(row.slot ?? 0),
                }}
              />
            </span>
            <span className="w-20 shrink-0 whitespace-nowrap text-right text-xs tabular-nums">{format(row.value)}</span>
          </>
        );
        return (
          <li key={row.key}>
            {onSelect ? (
              <button
                type="button"
                onClick={() => onSelect(row.key)}
                className="flex w-full items-center gap-2 rounded px-1 py-0.5 hover:bg-accent"
              >
                {body}
              </button>
            ) : (
              <div className="flex items-center gap-2 px-1 py-0.5">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// --- Calendar heatmap ---------------------------------------------------------

const HEAT_METRIC: Record<StatsMetric, keyof DayTotals> = {
  chats: "chats",
  prompts: "prompts",
  output: "output_tokens",
  cost: "cost_usd",
};

/** Whole weeks, Monday first. `days` must start on a Monday (the server does that). */
export function CalendarHeatmap({ days, metric }: { days: DayTotals[]; metric: StatsMetric }) {
  const [ref, { width }] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const field = HEAT_METRIC[metric];
  const values = days.map((d) => Number(d[field]) || 0);
  const level = heatLevels(values);
  const weeks = Math.ceil(days.length / 7);
  const labelW = 28;
  const top = 16;
  const cell = Math.max(6, Math.min(22, Math.floor((width - labelW) / weeks) - 2));
  const step = cell + 2;
  const months: { x: number; label: string }[] = [];
  for (let w = 0; w < weeks; w += 1) {
    const day = days[w * 7];
    if (!day) continue;
    const date = parseDay(day.date);
    const prev = w > 0 ? parseDay(days[(w - 1) * 7].date) : null;
    if (!prev || prev.getMonth() !== date.getMonth())
      months.push({ x: labelW + w * step, label: date.toLocaleString(undefined, { month: "short" }) });
  }

  return (
    <div ref={ref} className="relative w-full">
      {width > 0 && (
        <svg width={labelW + weeks * step} height={top + 7 * step} className="block" role="img" aria-label="Activity by day; use the table view for exact values">
          {months.map((m, i) =>
            // Skip a label that would collide with the previous one.
            i > 0 && m.x - months[i - 1].x < 28 ? null : (
              <text key={m.x} x={m.x} y={10} className="fill-muted-foreground text-[0.6875rem]">
                {m.label}
              </text>
            ),
          )}
          {["Mon", "", "Wed", "", "Fri", "", ""].map((label, row) =>
            label ? (
              <text key={label} x={0} y={top + row * step + cell / 2} dy="0.32em" className="fill-muted-foreground text-[0.6875rem]">
                {label}
              </text>
            ) : null,
          )}
          {days.map((day, i) => (
            <rect
              key={day.date}
              x={labelW + Math.floor(i / 7) * step}
              y={top + (i % 7) * step}
              width={cell}
              height={cell}
              rx={2}
              fill={`var(--seq-${level(values[i])})`}
              stroke={hover === i ? "hsl(var(--foreground))" : "none"}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
            />
          ))}
        </svg>
      )}
      {hover != null && (
        <div
          className="pointer-events-none absolute z-10 rounded-md border border-border bg-popover px-2.5 py-1.5 text-xs shadow-lg"
          style={{
            top: top + ((hover % 7) + 1) * step + 4,
            left: Math.min(Math.max(0, labelW + Math.floor(hover / 7) * step - 60), Math.max(0, width - 180)),
          }}
        >
          <p className="font-medium">{longDay(days[hover].date)}</p>
          <p className="text-muted-foreground">
            {days[hover].chats} chats · {days[hover].prompts} prompts ·{" "}
            {formatMetric("output", days[hover].output_tokens)} out · {formatMetric("cost", days[hover].cost_usd)}
          </p>
        </div>
      )}
      <div className="mt-2 flex items-center gap-1 text-[0.6875rem] text-muted-foreground">
        <span>Less</span>
        {[0, 1, 2, 3, 4, 5].map((l) => (
          <span key={l} className="h-2.5 w-2.5 rounded-[2px]" style={{ background: `var(--seq-${l})` }} />
        ))}
        <span>More</span>
      </div>
    </div>
  );
}

export function DayTable({ days, metric }: { days: DayTotals[]; metric: StatsMetric }) {
  return (
    <div className="max-h-72 overflow-auto rounded-md border border-border">
      <table className="w-full text-xs tabular-nums">
        <thead className="sticky top-0 bg-card text-muted-foreground">
          <tr>
            {["Day", "Chats", "Prompts", "Output", "API value"].map((h, i) => (
              <th key={h} className={cn("px-2 py-1.5 font-medium", i ? "text-right" : "text-left")}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...days].reverse().map((d) => (
            <tr key={d.date} className="border-t border-border">
              <td className="px-2 py-1">{longDay(d.date)}</td>
              {(["chats", "prompts", "output", "cost"] as const).map((m) => (
                <td key={m} className={cn("px-2 py-1 text-right", m === metric && "font-medium")}>
                  {formatMetric(m, Number(d[HEAT_METRIC[m]]))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- Stat tiles -----------------------------------------------------------------

/** A headline number and how it compares with a baseline, in words, not colour. */
export function StatTile({
  label,
  value,
  compare,
  compareLabel = "vs 7-day average",
  hint,
}: {
  label: string;
  value: string;
  compare?: { now: number; then: number };
  compareLabel?: string;
  hint?: string;
}) {
  let change: ReactNode = null;
  if (compare) {
    const { now, then } = compare;
    const pct = then > 0 ? Math.round(((now - then) / then) * 100) : null;
    const Icon = pct == null || Math.abs(pct) < 5 ? ArrowRight : pct > 0 ? ArrowUpRight : ArrowDownRight;
    change = (
      <p className="mt-1 inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Icon size={12} aria-hidden />
        {pct == null ? "nothing in the week before" : `${pct > 0 ? "+" : ""}${pct}% ${compareLabel}`}
      </p>
    );
  }
  return (
    <div className="rounded-[0.625rem] border border-border bg-card px-4 py-3" title={hint}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tracking-tight">{value}</p>
      {change}
    </div>
  );
}
