/**
 * One line per step of a turn: what the agent did, in words.
 *
 * Pure and unit tested (`steps.test.ts`). Tool names differ between Claude,
 * Codex, Gemini, OpenCode, Kilo and T3 Code, so rows are chosen by the typed
 * detail first and by the tool's name second.
 */

import type { Block, TurnStep } from "./types";

export type StepIcon =
  | "think"
  | "read"
  | "write"
  | "edit"
  | "run"
  | "search"
  | "web"
  | "agent"
  | "wait"
  | "message"
  | "browser"
  | "plan"
  | "question"
  | "skill"
  | "stop"
  | "tool"
  | "event"
  | "narration"
  | "error";

export interface StepLine {
  icon: StepIcon;
  /** Steps fold together when 3 or more in a row share a group. */
  group: string;
  verb: string;
  /** What the step acted on: a file name, a command, a query. */
  object: string;
  /** Show `object` in the code font. */
  mono: boolean;
  /** Right-aligned result: "+24 −6", "16 passed", "exit 1". */
  outcome: string;
  error: boolean;
  /** Steps that only make sense with "Show system steps" on. */
  hidden: boolean;
}

type ToolBlock = Extract<Block, { kind: "tool_use" }>;

export function basename(path: string): string {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function oneLine(text: string, max = 80): string {
  const line = text.trim().split("\n")[0].replace(/\s+/g, " ");
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

function host(url: string): string {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return oneLine(url, 50);
  }
}

/** "16 passed", "2 failed" from common test runners' summaries. */
export function testOutcome(output: string): string {
  if (!output) return "";
  const tail = output.slice(-2000);
  const failed = tail.match(/(\d+) (?:failed|fail\b|failing)/i);
  const passed = tail.match(/(\d+) (?:passed|pass\b|passing)/i);
  if (failed && Number(failed[1]) > 0) return `${failed[1]} failed`;
  if (passed) return `${passed[1]} passed`;
  return "";
}

export function formatSeconds(ms: number | null | undefined): string {
  if (ms == null || ms < 0) return "";
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

/** The tool's name without its MCP prefix: `mcp__t3-code__delegate_task` → `delegate_task`. */
export function toolName(name: string): { server: string; tool: string } {
  const parts = name.split("__");
  if (parts[0] === "mcp" && parts.length >= 3)
    return { server: parts[1], tool: parts.slice(2).join("__") };
  return { server: "", tool: name };
}

function firstString(input: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = input[key];
    if (typeof value === "string" && value.trim()) return value;
  }
  for (const value of Object.values(input))
    if (typeof value === "string" && value.trim() && value.length < 200) return value;
  return "";
}

const line = (part: Partial<StepLine> & Pick<StepLine, "icon" | "verb">): StepLine => ({
  group: part.icon,
  object: "",
  mono: false,
  outcome: "",
  error: false,
  hidden: false,
  ...part,
});

export function describeTool(block: ToolBlock): StepLine {
  const detail = block.detail;
  const running = block.status === "running" || block.status === "pending";
  const error = block.status === "error" || Boolean(block.error);
  const done = (past: string, present: string) => (running ? present : past);

  switch (detail.category) {
    case "file_read":
      return line({
        icon: "read",
        verb: done("Read", "Reading"),
        object: basename(detail.path),
        mono: true,
        error,
      });
    case "file_write":
      return line({
        icon: "write",
        verb: done("Created", "Creating"),
        object: basename(detail.path),
        mono: true,
        outcome: detail.content ? `${detail.content.split("\n").length} lines` : "",
        error,
      });
    case "file_edit":
      return line({
        icon: "edit",
        verb: done("Edited", "Editing"),
        object: basename(detail.path),
        mono: true,
        outcome:
          detail.additions || detail.deletions
            ? `+${detail.additions} −${detail.deletions}`
            : "",
        error,
      });
    case "command": {
      const tests = testOutcome(detail.output);
      const failed = detail.exit_code != null && detail.exit_code !== 0;
      return line({
        icon: "run",
        verb: done("Ran", "Running"),
        object: oneLine(detail.command, 70),
        mono: true,
        outcome: tests || (failed ? `exit ${detail.exit_code}` : formatSeconds(block.duration_ms)),
        error: error || failed || tests.endsWith("failed"),
      });
    }
    case "search": {
      const name = block.name.toLowerCase();
      if (name === "toolsearch")
        return line({ icon: "tool", group: "system", verb: "Loaded tools", hidden: true, error });
      const web = /web|tinysearch|google/.test(name);
      const matches = detail.output ? detail.output.trim().split("\n").filter(Boolean).length : 0;
      return line({
        icon: web ? "web" : "search",
        verb: web ? done("Searched the web", "Searching the web") : done("Searched", "Searching"),
        object: `"${oneLine(detail.query, 60)}"`,
        outcome: !web && matches ? `${matches} ${matches === 1 ? "match" : "matches"}` : "",
        error,
      });
    }
    case "subagent":
      return line({
        icon: "agent",
        verb: done("Delegated", "Delegating"),
        object: detail.description || oneLine(detail.prompt, 60) || detail.agent_type,
        outcome: detail.agent_type,
        error,
      });
    default:
      return describeGeneric(block, detail.input ?? {}, running, error);
  }
}

function describeGeneric(
  block: ToolBlock,
  input: Record<string, unknown>,
  running: boolean,
  error: boolean,
): StepLine {
  const { server, tool } = toolName(block.name);
  const name = tool.toLowerCase();
  const done = (past: string, present: string) => (running ? present : past);
  const title = firstString(input, ["title", "description", "summary"]);

  if (/^(t3_background_wait|taskoutput|bashoutput|wait_agent|wait)$/.test(name))
    return line({
      icon: "wait",
      verb: done("Waited", "Waiting"),
      object: title || firstString(input, ["task_id", "bash_id", "taskIds"]) || "on background work",
      outcome: formatSeconds(block.duration_ms),
      error,
    });
  if (name === "t3_thread_wait")
    return line({ icon: "wait", verb: done("Waited on", "Waiting on"), object: title || "a thread", error });
  if (/^(taskstop|killshell|task_cancel)$/.test(name))
    return line({ icon: "stop", verb: "Stopped", object: firstString(input, ["task_id", "shell_id", "taskId"]) || "a background task", error });
  if (/^(delegate_task|spawn_agent|agent|task)$/.test(name))
    return line({
      icon: "agent",
      verb: done("Delegated", "Delegating"),
      object: title || oneLine(firstString(input, ["task", "prompt", "message"]), 60),
      error,
    });
  if (/^(t3_thread_send|sendmessage|send_input|message_agent)$/.test(name))
    return line({ icon: "message", verb: "Messaged", object: title || firstString(input, ["to", "threadId", "thread_id"]) || "an agent", error });
  if (name === "t3_thread_read")
    return line({ icon: "read", group: "thread", verb: "Read thread", object: firstString(input, ["threadId", "thread_id"]), mono: true, error });
  if (name.startsWith("preview_") || /^(navigate|click|screenshot|browser_)/.test(name))
    return line({
      icon: "browser",
      verb: "Used the browser",
      object: name.replace(/^preview_/, "").replace(/_/g, " ") + (typeof input.url === "string" ? ` ${host(input.url)}` : ""),
      error,
    });
  if (/^html_(render|preview)$/.test(name))
    return line({ icon: "browser", group: "html", verb: "Rendered", object: "HTML preview", error });
  if (/^(todowrite|update_plan)$/.test(name)) {
    const items = (input.todos ?? input.plan) as { status?: string }[] | undefined;
    const total = Array.isArray(items) ? items.length : 0;
    const finished = Array.isArray(items) ? items.filter((i) => i?.status === "completed").length : 0;
    return line({ icon: "plan", verb: "Updated the plan", outcome: total ? `${finished}/${total}` : "", error });
  }
  if (name === "exitplanmode") return line({ icon: "plan", verb: "Proposed a plan", error });
  if (/^(askuserquestion|request_user_input)$/.test(name))
    return line({ icon: "question", verb: "Asked", object: oneLine(firstString(input, ["question"]) || questionOf(input), 70), error });
  if (name === "toolsearch")
    return line({ icon: "tool", group: "system", verb: "Loaded tools", object: oneLine(firstString(input, ["query"]), 50), hidden: true, error });
  if (name === "skill")
    return line({ icon: "skill", verb: "Used skill", object: firstString(input, ["skill", "name"]), mono: true, error });
  if (/^(webfetch|web_fetch|fetch)$/.test(name))
    return line({ icon: "web", verb: done("Fetched", "Fetching"), object: host(firstString(input, ["url"])), error });
  if (/^(websearch|web_search)$/.test(name) || block.name.startsWith("Web · "))
    return line({ icon: "web", verb: done("Searched the web", "Searching the web"), object: `"${oneLine(firstString(input, ["query", "q"]), 60)}"`, error });
  if (/^(view_image|viewimage)$/.test(name))
    return line({ icon: "read", verb: "Viewed", object: basename(firstString(input, ["path", "file_path"])), mono: true, error });

  const arg = oneLine(firstString(input, ["path", "file_path", "query", "command", "url", "name"]), 50);
  return line({
    icon: error ? "error" : "tool",
    group: `tool:${block.name}`,
    verb: server ? `${prettyServer(server)} · ${tool}` : tool,
    object: arg,
    error,
  });
}

function questionOf(input: Record<string, unknown>): string {
  const questions = input.questions;
  if (Array.isArray(questions) && questions[0] && typeof questions[0] === "object") {
    const first = questions[0] as Record<string, unknown>;
    if (typeof first.question === "string") return first.question;
  }
  return "";
}

function prettyServer(server: string): string {
  return server.replace(/^claude_ai_/, "").replace(/[-_]/g, " ");
}

export function describeThinking(block: Extract<Block, { kind: "thinking" }>): StepLine {
  return line({ icon: "think", verb: "Thought", object: block.subject ?? "" });
}

export function describeEvent(step: TurnStep): StepLine {
  if (step.event === "task_finished")
    return line({ icon: "event", group: "event", verb: "Background task finished", object: step.title === "Background task finished" ? "" : step.title });
  if (step.event === "delegate_finished")
    return line({ icon: "agent", group: "event", verb: step.title || "Delegated task finished" });
  if (step.event === "error")
    return line({ icon: "error", group: "error", verb: "Error", object: oneLine(step.title, 90), error: true });
  return line({ icon: "event", group: "system", verb: "System", object: oneLine(step.title, 90), hidden: true });
}

/** A step's line, given the block it refers to (if loaded). */
export function describeStep(step: TurnStep, block: Block | undefined): StepLine {
  if (step.kind === "event") return describeEvent(step);
  if (step.kind === "narration")
    return line({ icon: "narration", group: "narration", verb: block?.kind === "text" ? oneLine(block.text, 160) : "" });
  if (block?.kind === "thinking") return describeThinking(block);
  if (block?.kind === "tool_use") return describeTool(block);
  return line({ icon: "tool", verb: step.title || "Step" });
}

export type Folded<T> =
  | { type: "one"; item: T; line: StepLine }
  | { type: "group"; group: string; items: { item: T; line: StepLine }[]; summary: string };

const PLURAL: Record<string, [string, string]> = {
  read: ["Read", "files"],
  edit: ["Edited", "files"],
  write: ["Created", "files"],
  run: ["Ran", "commands"],
  search: ["Searched", "times"],
  web: ["Looked up", "pages"],
  think: ["Thought", "times"],
  browser: ["Used the browser", "steps"],
  wait: ["Waited", "times"],
  event: ["", "background tasks finished"],
};

function groupSummary(group: string, lines: StepLine[]): string {
  const [verb, noun] = PLURAL[group] ?? ["", "steps"];
  const n = lines.length;
  let text = `${verb} ${n} ${noun}`.trim();
  if (group === "edit") {
    const files = new Set(lines.map((l) => l.object));
    if (files.size === 1) text = `Edited ${[...files][0]} ×${n}`;
  }
  return text;
}

/** Interim text, delegations, plans and questions are read one by one. */
const NEVER_FOLD = new Set(["narration", "agent", "plan", "question"]);

/**
 * Three or more steps of the same kind in a row fold into one row. Errors are
 * never folded away: a failed step breaks the run and stays its own row.
 */
export function foldSteps<T>(items: { item: T; line: StepLine }[], min = 3): Folded<T>[] {
  const out: Folded<T>[] = [];
  let run: { item: T; line: StepLine }[] = [];
  const flush = () => {
    if (run.length >= min && !NEVER_FOLD.has(run[0].line.group))
      out.push({ type: "group", group: run[0].line.group, items: run, summary: groupSummary(run[0].line.group, run.map((r) => r.line)) });
    else for (const r of run) out.push({ type: "one", item: r.item, line: r.line });
    run = [];
  };
  for (const entry of items) {
    if (entry.line.error) {
      flush();
      out.push({ type: "one", item: entry.item, line: entry.line });
      continue;
    }
    if (run.length && run[0].line.group !== entry.line.group) flush();
    run.push(entry);
  }
  flush();
  return out;
}

/** "Worked for 4m 12s · 3 thoughts · 9 tools · 1 agent · 1 wait"; zero parts are left out. */
export function workSummary(
  counts: { thoughts: number; tools: number; agents: number; waits: number; errors: number },
  durationMs: number | null,
  status: "done" | "running" | "interrupted" | "error",
): string {
  const parts: string[] = [];
  const duration = formatSeconds(durationMs);
  if (status === "running") parts.push(duration ? `Working for ${duration}` : "Working");
  else if (status === "interrupted") parts.push(duration ? `Stopped after ${duration}` : "Stopped");
  else if (duration) parts.push(`Worked for ${duration}`);
  const count = (n: number, one: string, many: string) => {
    if (n > 0) parts.push(`${n} ${n === 1 ? one : many}`);
  };
  count(counts.thoughts, "thought", "thoughts");
  count(counts.tools, "tool", "tools");
  count(counts.agents, "agent", "agents");
  count(counts.waits, "wait", "waits");
  count(counts.errors, "error", "errors");
  return parts.join(" · ");
}
