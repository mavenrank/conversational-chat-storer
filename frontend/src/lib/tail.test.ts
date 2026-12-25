import { test } from "node:test";
import assert from "node:assert/strict";
import { mergeOutline, mergePages, type TailEvent } from "./tail";
import type { ChatOutline, Turn, TurnPage } from "./types";

const turn = (index: number, prompt = `p${index}`): Turn => ({
  index, prompt, prompt_kind: "text", context: [], started_at: null, ended_at: null,
  duration_ms: null, counts: { thoughts: 0, tools: 0, agents: 0, waits: 0, errors: 0, events: 0 },
  status: "done", output_tokens: 0, cost_usd: null, models: [], first: index * 2, last: index * 2 + 1,
  compacted_before: false, prompt_ref: index * 2, steps: [], answer: [],
});

test("tail events replace and extend the newest page", () => {
  const page = (start: number, n: number): TurnPage => ({
    version: "v", total: 10, start, turns: Array.from({ length: n }, (_, i) => turn(start + i)), messages: {},
  });
  const data = { pages: [page(0, 8), page(8, 2)], pageParams: [{}, {}] };
  const event: TailEvent = { total: 11, turns: [{ ...turn(9), status: "running" }, turn(10)], messages: { "20": {} as never } };
  const merged = mergePages(data, event);
  assert.equal(merged.pages[0], data.pages[0]);
  assert.deepEqual(merged.pages[1].turns.map((t) => [t.index, t.status]), [[8, "done"], [9, "running"], [10, "done"]]);
  assert.ok("20" in merged.pages[1].messages);
});

test("tail events update the outline headers", () => {
  const outline = { id: "x", version: "v", session: {} as never, turns: [turn(0), turn(1)] } as ChatOutline;
  const merged = mergeOutline(outline, { total: 3, turns: [turn(2, "new")], messages: {} });
  assert.deepEqual(merged.turns.map((t) => t.prompt), ["p0", "p1", "new"]);
  assert.ok(!("steps" in merged.turns[2]));
});
