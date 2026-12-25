import { test } from "node:test";
import assert from "node:assert/strict";
import { formatMetric, heatLevels, labelEvery, niceTicks } from "./scale";

test("picks round ticks that cover the maximum", () => {
  assert.deepEqual(niceTicks(7), [0, 2, 4, 6, 8]);
  assert.deepEqual(niceTicks(680), [0, 200, 400, 600, 800]);
  assert.deepEqual(niceTicks(0), [0, 1]);
});

test("spreads heat levels by quantile so one big day does not flatten the rest", () => {
  const level = heatLevels([0, 1, 2, 3, 4, 5, 1000]);
  assert.equal(level(0), 0);
  assert.equal(level(1), 1);
  assert.ok(level(5) > level(2));
  assert.equal(level(1000), 5);
});

test("thins x labels to fit", () => {
  assert.equal(labelEvery(90, 900), 6);
  assert.equal(labelEvery(7, 900), 1);
});

test("formats each measure", () => {
  assert.equal(formatMetric("cost", 0.33), "$0.33");
  assert.equal(formatMetric("cost", 2100), "$2.1k");
  assert.equal(formatMetric("output", 680298), "680.3k");
  assert.equal(formatMetric("prompts", 32), "32");
});
