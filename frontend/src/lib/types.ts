/**
 * Mirrors the backend's pydantic models. Kept hand-written rather than
 * generated so the shapes stay readable; they are small and change rarely.
 */

export type SourceId = "claude" | "gemini" | "opencode" | "kilocode" | "codex";

export type Role = "user" | "assistant" | "system" | "info" | "error";

export type ToolStatus = "pending" | "running" | "completed" | "error";

/** Fields present on every payload that can be elided for lazy loading. */
export interface HeavyMeta {
  elided: boolean;
  size_bytes: number;
}

export type ToolDetail =
  | ({
      category: "file_read";
      path: string;
      content: string;
      truncated: boolean;
    } & HeavyMeta)
  | ({ category: "file_write"; path: string; content: string } & HeavyMeta)
  | ({
      category: "file_edit";
      path: string;
      old_text: string;
      new_text: string;
      unified_diff: string;
      additions: number;
      deletions: number;
    } & HeavyMeta)
  | ({
      category: "command";
      command: string;
      output: string;
      exit_code: number | null;
    } & HeavyMeta)
  | ({ category: "search"; query: string; output: string } & HeavyMeta)
  | ({
      category: "subagent";
      agent_type: string;
      description: string;
      prompt: string;
      result: string;
      child_session_id: string | null;
    } & HeavyMeta)
  | ({
      category: "generic";
      input: Record<string, unknown>;
      output: string;
    } & HeavyMeta);

export type Block =
  | { kind: "text"; text: string }
  | {
      kind: "thinking";
      text: string;
      subject: string | null;
      elided: boolean;
      size_bytes: number;
    }
  | {
      kind: "tool_use";
      tool_id: string | null;
      name: string;
      status: ToolStatus;
      error: string | null;
      duration_ms: number | null;
      detail: ToolDetail;
    };

export interface Usage {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  cache_write_tokens: number;
  cache_write_1h_tokens: number;
  thinking_tokens: number;
  tool_tokens: number;
  cost_usd: number | null;
  total_tokens: number;
}

export interface Message {
  id: string;
  role: Role;
  blocks: Block[];
  started_at: string | null;
  completed_at: string | null;
  model: string | null;
  provider: string | null;
  usage: Usage | null;
  is_sidechain: boolean;
  duration_ms: number | null;
  text: string;
}

export interface ProjectRef {
  id: string;
  name: string;
  path: string;
}

export interface Activity {
  state: "working" | "waiting_on_you" | "waiting_background" | "delegated" | "idle" | "settled";
  waiting_on: string[];
  children_running: number;
}

export interface SessionSummary {
  id: string;
  source: SourceId;
  title: string;
  project: ProjectRef | null;
  cwd: string;
  created_at: string | null;
  updated_at: string | null;
  message_count: number;
  counts_exact: boolean;
  run_status: "running" | "idle" | "unknown";
  status_updated_at: string | null;
  is_archived: boolean;
  /** Turns the human actually typed — what the UI leads with. */
  user_message_count: number;
  models: string[];
  usage: Usage;
  cost_estimate: CostEstimate | null;
  is_subagent: boolean;
  is_approval_review: boolean;
  parent_session_id: string | null;
  subagent_count: number;
  approval_review_count: number;
  is_fork: boolean;
  fork_of: string | null;
  fork_count: number;
  source_path: string;
  /** Machine that recorded the chat; null means this one. */
  device: string | null;
  /** App that started it, as the tool records it ("t3-code", "Codex Desktop"). */
  client: string;
  /** Started by a script or another program, not typed in a chat app. */
  is_automated: boolean;
  /** For automated chats, what ran it ("Cadence comparison", "claude -p"). */
  automation: string;
  /** The tool no longer has it; served from CCS's own backup. */
  from_archive: boolean;
  /** What the chat is doing now; absent for idle chats CCS knows little about. */
  activity?: Activity | null;
  /** How the last turn ended when it did not finish normally. */
  ending?: Ending;
  /** Another agent started this chat (a T3 Code delegate or subagent). */
  started_by_agent?: boolean;
  /** Other transcripts of the same T3 Code thread, from switching provider. */
  thread_chats?: string[];
}

export type Ending = "" | "usage_limit" | "error" | "interrupted" | "stopped";

export interface CostEstimate {
  estimated_usd: number | null;
  priced_requests: number;
  unpriced_requests: number;
  unpriced_models: string[];
  missing_usage_tokens: number;
  calculated_at: string | null;
  is_stale: boolean;
  complete: boolean;
  rates_verified_at: string;
  /** Plan-only models the API does not sell (Codex's approval reviewer). */
  included_models: string[];
  /** Priced from token totals at one model's base rate. */
  approximate: boolean;
  /** The tool recorded no token usage. */
  no_usage: boolean;
}

export interface CostStats {
  recorded_usd: number;
  estimated_usd: number | null;
  session_count: number;
  processed_sessions: number;
  estimated_sessions: number;
  unpriced_sessions: number;
  approximate_sessions: number;
  no_usage_sessions: number;
  failed_sessions: number;
  error: string | null;
  unpriced_models: string[];
  included_models: string[];
  updated_at: string | null;
  running: boolean;
  rates_verified_at: string;
  sources: { name: string; url: string; date?: string | null }[];
}

export interface SessionDetail extends SessionSummary {
  messages: Message[];
  subagents: SessionSummary[];
  approval_reviews: SessionSummary[];
  forks: SessionSummary[];
}

export interface SourceStatus {
  id: SourceId;
  display_name: string;
  available: boolean;
  root: string;
  session_count: number;
  error: string | null;
}

export interface SearchTurnHit {
  turn: number;
  part: "prompt" | "answer" | "work";
  /** Plain text; matches sit between \x02 and \x03 (see lib/search.ts). */
  snippet: string;
}

export interface SearchResult {
  session: SessionSummary;
  hits: SearchTurnHit[];
  in_title: boolean;
}

export interface SearchResponse {
  query: string;
  ready: boolean;
  progress: [number, number];
  results: SearchResult[];
  truncated: boolean;
}

export interface SearchStatus {
  ready: boolean;
  progress: [number, number];
  size_bytes: number;
}

export interface SearchParams {
  q: string;
  source?: string[];
  device?: string;
  chat?: string;
  since?: string;
  limit?: number;
}

export interface Stats {
  session_count: number;
  message_count: number;
  message_count_is_complete: boolean;
  /**
   * Reported as a breakdown, not one sum. Agent loops resend the whole
   * conversation each request, so summed `input` (and cache reads) counts the
   * same context many times over. `output_tokens` is the only figure that
   * reflects text actually generated, so the UI leads with it.
   */
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  thinking_tokens: number;
  cumulative_tokens: number;
  total_cost_usd: number;
  by_source: Record<string, number>;
  by_model: Record<string, number>;
}

export interface ArchiveRun {
  started_at: string;
  finished_at: string;
  added: number;
  updated: number;
  unchanged: number;
  failed: number;
  skipped: number;
}

export interface ArchiveStats {
  session_count: number;
  by_source: Record<string, number>;
  root: string;
  size_bytes: number;
  last_run: ArchiveRun | null;
  /** Chats the tools no longer have; history shows them from the backup. */
  only_in_archive: number;
}

export interface DeviceStatus {
  name: string;
  url: string | null;
  local: boolean;
  online: boolean;
  session_count: number;
  last_seen: string | null;
  error: string | null;
  /** ccsweb version; older peers do not report it. */
  version: string | null;
  poll_seconds: number | null;
  enabled: boolean;
  /** A token is set. The token itself is never sent to the browser. */
  has_token: boolean;
  sources: Record<string, number>;
  last_chat_at: string | null;
  /** Chats from this machine that have a backup here. */
  archived: number;
  running: number;
}

export interface DeviceEdit {
  url?: string;
  poll_seconds?: number;
  enabled?: boolean;
  /** Write-only: a new token, or "" to remove it. */
  token?: string;
}

export interface Subscription {
  provider: string;
  plan: string;
  start: string;
  end: string;
  monthly_amount: number | null;
  currency: string;
  confirmed: boolean;
  note: string;
}

export interface SpendMonth {
  month: string;
  paid: Record<string, number>;
  unknown_paid: string[];
  api_value_usd: number;
  api_value_by_provider: Record<string, number>;
  chats_by_provider: Record<string, number>;
}

export interface SpendReport {
  ledger: { subscriptions: Subscription[]; source: "saved" | "inferred" };
  months: SpendMonth[];
  total_paid: Record<string, number>;
  total_api_value_usd: number;
  months_missing_amounts: number;
}

/** Delta projects and which project each chat's folder belongs to. */
export interface DeltaMatches {
  available: boolean;
  origin: "api" | "cli" | "cache" | null;
  projects: Record<
    string,
    { name: string; status: string | null; url: string | null; flags: string[] }
  >;
  sessions: Record<
    string,
    {
      project: string;
      git: boolean;
      branch: string | null;
      dirty: number;
      ahead: number;
      behind: number;
    }
  >;
}

/** One step of a turn: a thought, a tool call, interim text or an injected event. */
export interface TurnStep {
  kind: "thinking" | "tool" | "narration" | "event";
  /** `<message>.<block>` for blocks, `<message>` for whole-message events. */
  ref: string;
  event:
    | "task_finished"
    | "delegate_finished"
    | "compacted"
    | "system"
    | "error"
    | "info"
    | null;
  title: string;
  text: string;
  tool_id: string | null;
}

export interface TurnCounts {
  thoughts: number;
  tools: number;
  agents: number;
  waits: number;
  errors: number;
  events: number;
}

export interface TurnHeader {
  index: number;
  prompt: string;
  prompt_kind: "text" | "command" | "agent" | "none";
  context: { kind: string; title: string; ref: string }[];
  started_at: string | null;
  ended_at: string | null;
  duration_ms: number | null;
  counts: TurnCounts;
  status: "done" | "running" | "interrupted" | "error";
  output_tokens: number;
  cost_usd: number | null;
  models: string[];
  first: number;
  last: number;
  compacted_before: boolean;
}

export interface Turn extends TurnHeader {
  prompt_ref: number | null;
  steps: TurnStep[];
  answer: string[];
}

export interface ChatOutline {
  id: string;
  version: string;
  session: SessionDetail;
  turns: TurnHeader[];
}

export interface TurnPage {
  version: string;
  total: number;
  start: number;
  turns: Turn[];
  /** The messages these turns cover, keyed by message index. */
  messages: Record<string, Message>;
}

/** One chat in a family of agents (see backend links.py). */
export interface FamilyNode {
  /** A chat id, or `t3:<thread>` for a T3 Code thread CCS does not list. */
  id: string;
  parent: string | null;
  kind: "root" | "subagent" | "delegate" | "review" | "fork";
  title: string;
  source: string;
  model: string;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  device: string | null;
  listed: boolean;
  t3_thread: string | null;
}

export interface Family {
  root: string;
  current: string;
  nodes: FamilyNode[];
}

// --- Statistics, overview and projects (ccsweb/stats.py) -------------------

export type StatsBy = "none" | "source" | "model" | "device" | "client" | "project";
export type StatsMetric = "chats" | "prompts" | "output" | "cost";

export interface Series {
  key: string;
  label: string;
  /** Palette slot 0–7, fixed by all-time totals so a series keeps its colour. */
  slot: number;
  values: number[];
  total: number;
  /** For the folded "Other" series: the groups inside it. */
  members?: string[];
}

export interface Timeseries {
  bucket: "day" | "week";
  by: StatsBy;
  metric: StatsMetric;
  days: number;
  project: string | null;
  /** Start date of each bucket, `YYYY-MM-DD`, oldest first. */
  buckets: string[];
  series: Series[];
  total: number;
}

export interface DayTotals {
  date: string;
  chats: number;
  prompts: number;
  output_tokens: number;
  cost_usd: number;
  agents: number;
}

export interface Overview {
  generated: string;
  today: DayTotals & { active_chats: number };
  week_avg: Omit<DayTotals, "date">;
  /** Whole weeks, Monday first, ending today. */
  days: DayTotals[];
  busiest_projects: {
    id: string;
    name: string;
    delta: boolean;
    chats_7d: number;
    prompts_7d: number;
    last_at: string | null;
  }[];
}

export interface ProjectRow {
  id: string;
  name: string;
  /** Known to Delta; otherwise grouped by the folder's name. */
  delta: boolean;
  status: string | null;
  url: string | null;
  chats: number;
  automated: number;
  prompts: number;
  chats_7d: number;
  prompts_7d: number;
  output_tokens_30d: number;
  cost_30d: number;
  last_at: string | null;
  running: number;
  waiting: number;
  machines: string[];
  sources: Record<string, number>;
  branch: string | null;
  dirty: number;
  ahead: number;
}

export interface ProjectList {
  delta: boolean;
  origin: string | null;
  projects: ProjectRow[];
}

export interface ProjectDetail {
  project: ProjectRow;
  chats: SessionSummary[];
}

// --- Agents page (ccsweb/links.py runs) -------------------------------------

export interface AgentRun {
  root: FamilyNode;
  agents: number;
  by_kind: Partial<Record<FamilyNode["kind"], number>>;
  running: number;
  sources: Record<string, number>;
  models: Record<string, number>;
  started_at: string | null;
  ended_at: string | null;
  automation: string;
}

export interface AutomationLane {
  name: string;
  chats: number;
  last_at: string | null;
  sources: Record<string, number>;
  recent: { id: string; title: string; at: string; source: SourceId }[];
}

export interface AgentRuns {
  days: number;
  runs: AgentRun[];
  automations: AutomationLane[];
}
