/** Pure helpers for the SVG charts: axis ticks, value formats, heat levels. */

import { formatTokens } from "@/lib/format";
import type { StatsMetric } from "@/lib/types";

/** Round tick values from 0 up to at least `max`, about `count` steps. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let v = 0; v < max + step * 0.001; v += step) ticks.push(round(v));
  if (ticks[ticks.length - 1] < max) ticks.push(round(ticks[ticks.length - 1] + step));
  return ticks;
}

function round(v: number) {
  return Math.round(v * 1e6) / 1e6;
}

export function formatMetric(metric: StatsMetric, value: number): string {
  if (metric === "cost") {
    if (value === 0) return "$0";
    if (value < 1) return `$${value.toFixed(2)}`;
    if (value < 1000) return `$${value.toFixed(value < 10 ? 1 : 0)}`;
    return `$${(value / 1000).toFixed(1)}k`;
  }
  if (metric === "output") return formatTokens(Math.round(value));
  if (value >= 10_000) return `${(value / 1000).toFixed(0)}k`;
  return Math.round(value).toLocaleString();
}

export const METRIC_LABEL: Record<StatsMetric, string> = {
  chats: "Chats started",
  prompts: "Prompts",
  output: "Output tokens",
  cost: "API value",
};

/**
 * Five heat levels from quantiles of the non-zero values, so one huge day does
 * not flatten every other day to the lightest step. Zero is level 0.
 */
export function heatLevels(values: number[]): (value: number) => number {
  const positive = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (!positive.length) return () => 0;
  const at = (q: number) => positive[Math.min(positive.length - 1, Math.floor(q * positive.length))];
  const cuts = [at(0.2), at(0.4), at(0.6), at(0.8)];
  return (value) => {
    if (!(value > 0)) return 0;
    let level = 1;
    for (const cut of cuts) if (value > cut) level += 1;
    return Math.min(level, 5);
  };
}

/** Show every n-th x label so labels never touch (about `room` px each). */
export function labelEvery(count: number, width: number, room = 56): number {
  if (count <= 0 || width <= 0) return 1;
  return Math.max(1, Math.ceil((count * room) / width));
}

const SHORT = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const LONG = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  year: "numeric",
});

/** `YYYY-MM-DD` as a local calendar date (not UTC midnight). */
export function parseDay(day: string): Date {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function shortDay(day: string) {
  return SHORT.format(parseDay(day));
}

export function longDay(day: string, bucket: "day" | "week" = "day") {
  return bucket === "week" ? `Week of ${shortDay(day)}` : LONG.format(parseDay(day));
}
