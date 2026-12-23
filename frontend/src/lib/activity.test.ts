import { test } from "node:test";
import assert from "node:assert/strict";
import { activityOf } from "./activity";

const now = Date.parse("2026-12-23T12:00:00Z");

test("working chats with no recent writes read as stalled", () => {
  const working = { run_status: "running" as const, updated_at: "2026-12-23T11:58:00Z", activity: null };
  assert.equal(activityOf(working, now).state, "working");
  const quiet = { ...working, updated_at: "2026-12-23T11:30:00Z" };
  assert.equal(activityOf(quiet, now).label, "No activity for 30m");
});

test("T3 states have plain labels", () => {
  const asking = { run_status: "idle" as const, updated_at: null, activity: { state: "waiting_on_you" as const, waiting_on: ["1 open question or approval"], children_running: 0 } };
  assert.equal(activityOf(asking, now).label, "Needs your answer");
  const bg = { ...asking, activity: { state: "waiting_background" as const, waiting_on: ["bun build", "tests"], children_running: 0 } };
  assert.equal(activityOf(bg, now).label, "Waiting on 2 tasks");
});
