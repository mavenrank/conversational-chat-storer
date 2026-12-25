import { useMemo, useState } from "react";
import { Link, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { usePrefs } from "@/lib/prefs";
import { activityOf, isActive } from "@/lib/activity";
import type { StatsMetric } from "@/lib/types";
import { ChatRow } from "@/components/ChatRow";
import { Empty, Panel } from "@/components/Page";
import {
  CalendarHeatmap,
  ChartCard,
  DayTable,
  RankBars,
  Segmented,
  StatTile,
} from "@/components/charts/Charts";
import { formatMetric, METRIC_LABEL } from "@/components/charts/scale";
import { formatTokens } from "@/lib/format";

const METRICS: { value: StatsMetric; label: string }[] = [
  { value: "prompts", label: "Prompts" },
  { value: "chats", label: "Chats" },
  { value: "output", label: "Output" },
  { value: "cost", label: "API value" },
];

/** Statistics' first view: all-time totals, what runs now, today, the last six months. */
export function StatsOverview() {
  const navigate = useNavigate();
  const { includeSubagents, showApprovalReviews } = usePrefs();
  // The same listing the sidebar loads, so this costs no request.
  const { data: sessions } = useQuery(
    queries.sessions({ sources: undefined, includeSubagents, includeApprovalReviews: showApprovalReviews }),
  );
  const { data: overview } = useQuery(queries.overview());
  const { data: stats } = useQuery(queries.stats());
  const { data: costs } = useQuery(queries.costs());
  // Not money spent: what the same tokens would cost on each lab's API.
  const apiValue =
    costs && costs.updated_at != null ? costs.recorded_usd + (costs.estimated_usd ?? 0) : null;
  const partial = !!costs && (costs.running || costs.unpriced_sessions > 0);
  const [metric, setMetric] = useState<StatsMetric>("prompts");

  const { live, recent } = useMemo(() => {
    const rows = sessions ?? [];
    return {
      live: rows.filter((s) => isActive(activityOf(s).state)),
      recent: [...rows]
        .sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""))
        .slice(0, 8),
    };
  }, [sessions]);

  const today = overview?.today;
  const avg = overview?.week_avg;
  const tiles = today && avg && (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <StatTile
        label="Chats started today"
        value={today.chats.toLocaleString()}
        compare={{ now: today.chats, then: avg.chats }}
        hint={`${today.active_chats} chats had activity today`}
      />
      <StatTile label="Prompts" value={today.prompts.toLocaleString()} compare={{ now: today.prompts, then: avg.prompts }} />
      <StatTile
        label="Output tokens"
        value={formatMetric("output", today.output_tokens)}
        compare={{ now: today.output_tokens, then: avg.output_tokens }}
        hint="Includes agent runs"
      />
      <StatTile
        label="API value"
        value={formatMetric("cost", today.cost_usd)}
        compare={{ now: today.cost_usd, then: avg.cost_usd }}
        hint="What the same usage would cost at API rates; not money spent"
      />
    </div>
  );

  return (
      <div className="space-y-4">
        {stats && (
          <Panel title="All time">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 px-1 pb-1 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <Total label="Chats" value={stats.session_count.toLocaleString()} />
              <Total
                label="Messages"
                value={`${stats.message_count.toLocaleString()}${stats.message_count_is_complete ? "" : "+"}`}
                hint={stats.message_count_is_complete ? undefined : "Still counting older Codex chats"}
              />
              <Total label="Output tokens" value={formatTokens(stats.output_tokens)} />
              <Total label="Thinking tokens" value={formatTokens(stats.thinking_tokens)} />
              <Total
                label="Input and cached"
                value={formatTokens(stats.input_tokens + stats.cached_tokens)}
                hint="Context sent again on each request counts every time"
              />
              {costs && apiValue != null && (
                <Total
                  label="API value"
                  value={`$${Math.round(apiValue).toLocaleString()}${partial ? "+" : ""}`}
                  hint={`What this usage would cost at API prices, not money spent. Recorded by tools $${costs.recorded_usd.toFixed(2)}, estimated from tokens $${(costs.estimated_usd ?? 0).toFixed(2)}.${costs.unpriced_sessions ? ` ${costs.unpriced_sessions} chats still unpriced.` : ""}`}
                />
              )}
            </dl>
          </Panel>
        )}
        {live.length > 0 && (
          <Panel title={`Live now · ${live.length}`}>
            <div className="grid gap-x-3 md:grid-cols-2">
              {live.slice(0, 10).map((s) => (
                <ChatRow key={s.id} session={s} />
              ))}
            </div>
          </Panel>
        )}

        {tiles}
        <p className="-mt-2 text-xs text-muted-foreground">
          A chat's prompts, tokens and value count on the day it started.
        </p>

        {overview && (
          <ChartCard
            title={`${METRIC_LABEL[metric]} per day`}
            subtitle="The last 26 weeks"
            actions={<Segmented label="Measure" value={metric} options={METRICS} onChange={setMetric} />}
            table={<DayTable days={overview.days} metric={metric} />}
          >
            <CalendarHeatmap days={overview.days} metric={metric} />
          </ChartCard>
        )}

        <div className="grid gap-4 lg:grid-cols-2">
          <Panel
            title="Busiest projects this week"
            actions={
              <Link to="/projects" className="text-xs text-muted-foreground hover:text-foreground">
                All projects
              </Link>
            }
          >
            {overview?.busiest_projects.length ? (
              <div className="px-1 pb-1">
                <RankBars
                  rows={overview.busiest_projects.map((p) => ({
                    key: p.id,
                    label: p.name,
                    value: p.prompts_7d,
                    title: `${p.chats_7d} chats started this week`,
                  }))}
                  format={(v) => `${v} prompts`}
                  onSelect={(id) => void navigate({ to: "/projects/$projectId", params: { projectId: id } })}
                />
              </div>
            ) : (
              <Empty>No prompts in the last 7 days.</Empty>
            )}
          </Panel>
          <Panel title="Recent chats">
            {recent.length ? recent.map((s) => <ChatRow key={s.id} session={s} />) : <Empty>No chats yet.</Empty>}
          </Panel>
        </div>
      </div>
  );
}

function Total({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div title={hint}>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-base font-semibold tabular-nums tracking-tight">{value}</dd>
    </div>
  );
}
