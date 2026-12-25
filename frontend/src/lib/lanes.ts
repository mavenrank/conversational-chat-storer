/** Swimlane rows for a family of agents: tree order, depth, and time spans. */

import type { FamilyNode } from "./types";
import { parseTimestamp } from "./format";

export interface Lane {
  node: FamilyNode;
  depth: number;
  start: number | null;
  end: number | null;
  /** Number of agents below this one. */
  descendants: number;
}

const time = (iso: string | null) => {
  if (!iso) return null;
  const t = parseTimestamp(iso).getTime();
  return Number.isNaN(t) ? null : t;
};

/** Depth-first from the root, children by start time, so lanes read like the tree. */
export function laneRows(nodes: FamilyNode[], root: string): Lane[] {
  const children = new Map<string, FamilyNode[]>();
  const byId = new Map(nodes.map((n) => [n.id, n]));
  for (const node of nodes)
    if (node.parent && byId.has(node.parent))
      children.set(node.parent, [...(children.get(node.parent) ?? []), node]);
  for (const list of children.values())
    list.sort((a, b) => (time(a.started_at) ?? 0) - (time(b.started_at) ?? 0));

  const out: Lane[] = [];
  const seen = new Set<string>();
  const visit = (node: FamilyNode, depth: number): number => {
    if (seen.has(node.id)) return 0;
    seen.add(node.id);
    const lane: Lane = { node, depth, start: time(node.started_at), end: time(node.ended_at), descendants: 0 };
    if (lane.start != null && lane.end != null && lane.end < lane.start) lane.end = lane.start;
    out.push(lane);
    for (const child of children.get(node.id) ?? []) lane.descendants += 1 + visit(child, depth + 1);
    return lane.descendants;
  };
  const top = byId.get(root);
  if (top) visit(top, 0);
  // Anything not reachable from the root (should not happen) still gets a lane.
  for (const node of nodes) if (!seen.has(node.id)) visit(node, 1);
  return out;
}

/** The lanes of one node and everything below it. */
export function branch(lanes: Lane[], id: string): Lane[] {
  const index = lanes.findIndex((l) => l.node.id === id);
  if (index < 0) return lanes;
  return lanes.slice(index, index + lanes[index].descendants + 1);
}

/** Earliest start and latest end across lanes. */
export function spanOf(lanes: Lane[]): [number, number] | null {
  let lo = Infinity;
  let hi = -Infinity;
  for (const lane of lanes) {
    if (lane.start != null) lo = Math.min(lo, lane.start);
    const end = lane.end ?? lane.start;
    if (end != null) hi = Math.max(hi, end);
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  return [lo, hi > lo ? hi : lo + 60_000];
}

export function formatSpan(ms: number): string {
  if (ms < 60_000) return `${Math.max(1, Math.round(ms / 1000))}s`;
  const minutes = Math.round(ms / 60_000);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours}h ${minutes % 60}m`;
  return `${Math.round(hours / 24)}d`;
}

export interface Segment {
  start: number;
  end: number;
  /** Position and width on the axis, in percent. */
  left: number;
  width: number;
}

/**
 * A time axis with idle stretches folded away. Agents of a multi-day run work
 * in bursts; on a linear axis each burst is a sliver. Activity periods keep
 * their real proportions; each gap longer than `minGap` becomes a thin break.
 */
export function foldedScale(lanes: Lane[], minGap = 30 * 60_000) {
  const points: [number, number][] = [];
  lanes.forEach((lane, i) => {
    if (lane.start == null) return;
    const end = lane.end ?? lane.start;
    // The root's own bar spans everything; only its ends mark activity.
    if (i === 0 && lanes.length > 1) points.push([lane.start, lane.start], [end, end]);
    else points.push([lane.start, end]);
  });
  points.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const [s, e] of points) {
    const last = merged[merged.length - 1];
    if (last && s - last[1] <= minGap) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  // Every burst gets at least a minute so it stays visible.
  const spans = merged.map(([s, e]) => Math.max(e - s, 60_000));
  const active = spans.reduce((a, b) => a + b, 0) || 1;
  const gaps = merged.length - 1;
  const gapShare = gaps ? Math.min(0.3, gaps * 0.02) : 0;
  const gapWidth = gaps ? (gapShare * 100) / gaps : 0;
  const segments: Segment[] = [];
  let at = 0;
  merged.forEach(([s], i) => {
    const width = ((1 - gapShare) * 100 * spans[i]) / active;
    segments.push({ start: s, end: s + spans[i], left: at, width });
    at += width + gapWidth;
  });
  const x = (t: number) => {
    if (!segments.length) return 0;
    if (t <= segments[0].start) return segments[0].left;
    for (let i = 0; i < segments.length; i += 1) {
      const seg = segments[i];
      if (t <= seg.end) return seg.left + ((t - seg.start) / (seg.end - seg.start)) * seg.width;
      const next = segments[i + 1];
      if (next && t < next.start) {
        const into = (t - seg.end) / (next.start - seg.end);
        return seg.left + seg.width + into * gapWidth;
      }
    }
    const last = segments[segments.length - 1];
    return last.left + last.width;
  };
  return { x, segments };
}

/**
 * Pack lanes into as few rows as possible: a run goes on the first row where
 * it starts after the previous bar ends (by axis position, so folded time
 * packs too). A family of a hundred agents run in batches fits on a screen.
 */
export function packRows(lanes: Lane[], x: (t: number) => number, gap = 0.6): Lane[][] {
  const rows: { end: number; lanes: Lane[] }[] = [];
  const timed = lanes
    .filter((lane) => lane.start != null)
    .sort((a, b) => (a.start ?? 0) - (b.start ?? 0));
  for (const lane of timed) {
    const left = x(lane.start!);
    const right = Math.max(left + 0.3, x(lane.end ?? lane.start!));
    const row = rows.find((r) => r.end + gap <= left);
    if (row) {
      row.lanes.push(lane);
      row.end = right;
    } else rows.push({ end: right, lanes: [lane] });
  }
  return rows.map((r) => r.lanes);
}
