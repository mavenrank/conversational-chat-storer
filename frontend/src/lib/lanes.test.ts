import { test } from "node:test";
import assert from "node:assert/strict";
import { branch, foldedScale, formatSpan, laneRows, packRows, spanOf } from "./lanes";
import type { FamilyNode } from "./types";

const node = (id: string, parent: string | null, start: string, end: string): FamilyNode => ({
  id,
  parent,
  kind: parent ? "subagent" : "root",
  title: id,
  source: "claude",
  model: "",
  status: "",
  started_at: start,
  ended_at: end,
  device: null,
  listed: true,
  t3_thread: null,
});

const nodes = [
  node("root", null, "2026-12-23T10:00:00Z", "2026-12-23T12:00:00Z"),
  node("b", "root", "2026-12-23T11:00:00Z", "2026-12-23T11:30:00Z"),
  node("a", "root", "2026-12-23T10:10:00Z", "2026-12-23T10:20:00Z"),
  node("a1", "a", "2026-12-23T10:12:00Z", "2026-12-23T10:15:00Z"),
];

test("lanes follow the tree, children by start time", () => {
  const lanes = laneRows(nodes, "root");
  assert.deepEqual(
    lanes.map((l) => [l.node.id, l.depth, l.descendants]),
    [
      ["root", 0, 3],
      ["a", 1, 1],
      ["a1", 2, 0],
      ["b", 1, 0],
    ],
  );
});

test("a branch is a node and everything below it", () => {
  const lanes = laneRows(nodes, "root");
  assert.deepEqual(
    branch(lanes, "a").map((l) => l.node.id),
    ["a", "a1"],
  );
  const span = spanOf(branch(lanes, "a"));
  assert.ok(span);
  assert.equal(span[1] - span[0], 10 * 60_000);
});

test("spans read as short durations", () => {
  assert.equal(formatSpan(45_000), "45s");
  assert.equal(formatSpan(5 * 60_000), "5m");
  assert.equal(formatSpan(125 * 60_000), "2h 5m");
  assert.equal(formatSpan(3 * 86_400_000), "3d");
});

test("the folded scale squeezes idle gaps and keeps bursts in order", () => {
  const lanes = laneRows(
    [
      node("root", null, "2026-12-20T10:00:00Z", "2026-12-23T12:00:00Z"),
      node("a", "root", "2026-12-20T10:05:00Z", "2026-12-20T10:35:00Z"),
      node("b", "root", "2026-12-23T11:00:00Z", "2026-12-23T11:30:00Z"),
    ],
    "root",
  );
  const { x, segments } = foldedScale(lanes);
  assert.equal(segments.length, 2);
  const a = lanes[1];
  const b = lanes[2];
  // Each 30-minute burst gets a large share even though they are 3 days apart.
  assert.ok(x(a.end!) - x(a.start!) > 25);
  assert.ok(x(b.end!) - x(b.start!) > 25);
  assert.ok(x(b.start!) > x(a.end!));
});

test("packing puts runs that do not overlap on one row", () => {
  const lanes = laneRows(nodes, "root").slice(1); // a, a1, b
  const [lo, hi] = spanOf(lanes)!;
  const x = (t: number) => ((t - lo) / (hi - lo)) * 100;
  const rows = packRows(lanes, x);
  // a1 overlaps a; b starts after both end.
  assert.deepEqual(
    rows.map((row) => row.map((lane) => lane.node.id)),
    [["a", "b"], ["a1"]],
  );
});
