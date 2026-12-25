import { describe, test } from "node:test";
import assert from "node:assert/strict";
import type { Block, ToolDetail } from "./types";
import { describeTool, foldSteps, testOutcome, toolName, workSummary, type StepLine } from "./steps";

const heavy = { elided: false, size_bytes: 0 };
function tool(name: string, detail: ToolDetail, extra: Partial<Extract<Block, { kind: "tool_use" }>> = {}) {
  return { kind: "tool_use" as const, tool_id: null, name, status: "completed" as const, error: null, duration_ms: null, detail, ...extra };
}
const generic = (input: Record<string, unknown>) => ({ category: "generic" as const, input, output: "", ...heavy });

describe("step lines", () => {
  test("files show their name and edits their size", () => {
    const edit = describeTool(tool("Edit", { category: "file_edit", path: "C:\\src\\Slider.tsx", old_text: "", new_text: "", unified_diff: "", additions: 24, deletions: 6, ...heavy }));
    assert.equal(edit.verb, "Edited");
    assert.equal(edit.object, "Slider.tsx");
    assert.equal(edit.outcome, "+24 −6");
  });
  test("commands report test results and failures", () => {
    const run = describeTool(tool("Bash", { category: "command", command: "bun test\n--watch", output: " 16 pass\n 0 fail\n", exit_code: 0, ...heavy }));
    assert.equal(run.object, "bun test");
    assert.equal(run.outcome, "16 passed");
    const failed = describeTool(tool("Bash", { category: "command", command: "false", output: "", exit_code: 1, ...heavy }));
    assert.equal(failed.outcome, "exit 1");
    assert.equal(failed.error, true);
    assert.equal(testOutcome("=== 2 failed, 90 passed in 3s ==="), "2 failed");
  });
  test("T3 Code and MCP tools get their own verbs", () => {
    assert.deepEqual(toolName("mcp__t3-code__delegate_task"), { server: "t3-code", tool: "delegate_task" });
    assert.equal(describeTool(tool("mcp__t3-code__delegate_task", generic({ title: "Review the plan" }))).icon, "agent");
    assert.equal(describeTool(tool("mcp__t3-code__t3_background_wait", generic({}))).icon, "wait");
    assert.equal(describeTool(tool("ToolSearch", generic({ query: "select:Read" }))).hidden, true);
    assert.equal(describeTool(tool("TodoWrite", generic({ todos: [{ status: "completed" }, { status: "pending" }] }))).outcome, "1/2");
    assert.equal(describeTool(tool("WebFetch", generic({ url: "https://www.example.com/a" }))).object, "example.com");
    const other = describeTool(tool("mcp__claude_ai_Claude_Docs__batch", generic({ name: "x" })));
    assert.equal(other.verb, "Claude Docs · batch");
  });
  test("running steps read in the present tense", () => {
    assert.equal(describeTool(tool("Bash", { category: "command", command: "ls", output: "", exit_code: null, ...heavy }, { status: "running" })).verb, "Running");
  });
});

describe("folding", () => {
  const l = (group: string, error = false, object = "a.ts"): StepLine => ({ icon: "read", group, verb: "", object, mono: false, outcome: "", error, hidden: false });
  test("three or more of a kind fold; errors stay out", () => {
    const folded = foldSteps([l("read"), l("read"), l("read"), l("run"), l("run"), l("run", true), l("run")].map((line, item) => ({ item, line })));
    assert.deepEqual(folded.map((f) => f.type), ["group", "one", "one", "one", "one"]);
    assert.equal(folded[0].type === "group" && folded[0].summary, "Read 3 files");
  });
  test("delegations are never folded", () => {
    const folded = foldSteps([l("agent"), l("agent"), l("agent")].map((line, item) => ({ item, line })));
    assert.deepEqual(folded.map((f) => f.type), ["one", "one", "one"]);
  });
  test("repeated edits to one file name the file", () => {
    const folded = foldSteps([l("edit"), l("edit"), l("edit")].map((line, item) => ({ item, line })));
    assert.equal(folded[0].type === "group" && folded[0].summary, "Edited a.ts ×3");
  });
});

test("work summary leaves out zero parts", () => {
  const counts = { thoughts: 3, tools: 9, agents: 1, waits: 0, errors: 0 };
  assert.equal(workSummary(counts, 252_000, "done"), "Worked for 4m 12s · 3 thoughts · 9 tools · 1 agent");
  assert.equal(workSummary({ ...counts, thoughts: 0, tools: 0, agents: 0 }, null, "running"), "Working");
});
