import { useMemo, useState } from "react";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import type { StatsBy, StatsMetric } from "@/lib/types";
import { Page } from "@/components/Page";
import { ChartCard, Legend, RankBars, Segmented, SeriesTable, StackedBars } from "@/components/charts/Charts";
import { formatMetric, METRIC_LABEL } from "@/components/charts/scale";

export interface StatsSearch {
  days?: number;
  by?: StatsBy;
  metric?: StatsMetric;
  project?: string;
}

export const RANGES = [
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
  { value: 90, label: "90 days" },
  { value: 365, label: "1 year" },
];

export const METRICS: { value: StatsMetric; label: string }[] = [
  { value: "prompts", label: "Prompts" },
  { value: "chats", label: "Chats" },
  { value: "output", label: "Output" },
  { value: "cost", label: "API value" },
];

const DIMENSIONS: { value: StatsBy; label: string }[] = [
  { value: "source", label: "Tool" },
  { value: "model", label: "Model" },
  { value: "device", label: "Machine" },
  { value: "client", label: "App" },
  { value: "project", label: "Project" },
];

const BY_NOUN: Record<StatsBy, string> = {
  none: "",
  source: "tool",
  model: "main model",
  device: "machine",
  client: "app",
  project: "project",
};

export function validateStatsSearch(search: Record<string, unknown>): StatsSearch {
  const days = Number(search.days);
  return {
    days: RANGES.some((r) => r.value === days) ? days : undefined,
    by: DIMENSIONS.some((d) => d.value === search.by) ? (search.by as StatsBy) : undefined,
    metric: METRICS.some((m) => m.value === search.metric) ? (search.metric as StatsMetric) : undefined,
  };
}

/** `/stats`: one measure over time, split by one dimension. Every choice is in the URL. */
export function StatsPage() {
  const search = useSearch({ from: "/stats" });
  const navigate = useNavigate({ from: "/stats" });
  const days = search.days ?? 30;
  const by = search.by ?? "source";
  const metric = search.metric ?? "prompts";
  const set = (next: Partial<StatsSearch>) =>
    void navigate({ search: (prev) => ({ ...prev, ...next }), replace: true });

  return (
    <Page
      title="Statistics"
      subtitle="Chats on every machine. Prompts, tokens and value count on the day each chat started."
      actions={<Segmented label="Range" value={days} options={RANGES} onChange={(v) => set({ days: v })} />}
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Segmented label="Measure" value={metric} options={METRICS} onChange={(v) => set({ metric: v })} />
        <span className="text-xs text-muted-foreground">by</span>
        <Segmented label="Split by" value={by} options={DIMENSIONS} onChange={(v) => set({ by: v })} />
      </div>
      <SeriesChart days={days} by={by} metric={metric} />
    </Page>
  );
}

/** Stacked bars with a legend and per-series totals; shared with the project page. */
export function SeriesChart({
  days,
  by,
  metric,
  project,
  device,
  title,
}: {
  days: number;
  by: StatsBy;
  metric: StatsMetric;
  project?: string;
  device?: string;
  title?: string;
}) {
  const bucket = days > 90 ? "week" : "day";
  const { data, isLoading, error } = useQuery(
    queries.timeseries({ days, by, metric, bucket, project, device }),
  );
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const shown = useMemo(() => (data?.series ?? []).filter((s) => !hidden.has(s.key)), [data, hidden]);
  const toggle = (key: string) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const noun = BY_NOUN[by];

  return (
    <div className="space-y-4">
      <ChartCard
        title={title ?? `${METRIC_LABEL[metric]} per ${bucket}${noun ? `, by ${noun}` : ""}`}
        subtitle={data ? `${formatMetric(metric, data.total)} in total` : isLoading ? "Loading…" : undefined}
        table={data && <SeriesTable buckets={data.buckets} series={shown} metric={metric} bucket={bucket} />}
      >
        {error ? (
          <p className="py-10 text-center text-xs text-destructive">Could not load these numbers.</p>
        ) : data ? (
          <>
            <StackedBars buckets={data.buckets} series={shown} metric={metric} bucket={bucket} />
            <Legend series={data.series} metric={metric} hidden={hidden} onToggle={toggle} />
          </>
        ) : (
          <div className="h-56 animate-pulse rounded-md bg-muted/40" />
        )}
      </ChartCard>
      {data && data.series.length > 1 && (
        <ChartCard title={`Total by ${noun}`} subtitle={`The last ${days} days`}>
          <RankBars
            rows={[...data.series]
              .filter((s) => s.total > 0)
              .sort((a, b) => b.total - a.total)
              .map((s) => ({ key: s.key, label: s.label, value: s.total, slot: s.slot, title: s.members?.join(", ") }))}
            format={(v) => formatMetric(metric, v)}
          />
        </ChartCard>
      )}
    </div>
  );
}
