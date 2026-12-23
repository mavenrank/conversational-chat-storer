/** Typed API client. One function per endpoint, no client-side caching here — that is TanStack Query's job. */

import type {
  ArchiveStats,
  Block,
  SearchParams,
  SearchResponse,
  SearchStatus,
  SessionDetail,
  SessionSummary,
  SourceStatus,
  Stats,
  CostStats,
  DeviceStatus,
  DeviceEdit,
  SpendReport,
  Subscription,
  DeltaMatches,
  ChatOutline,
  Family,
  TurnPage,
  Timeseries,
  StatsBy,
  StatsMetric,
  Overview,
  ProjectList,
  ProjectDetail,
  AgentRuns,
} from "./types";

/** The browser's offset from UTC in minutes, so days end at local midnight. */
export const tzMinutes = () => -new Date().getTimezoneOffset();

/** Carries the HTTP status so views can tell "gone" apart from "failed". */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${response.status} ${response.statusText} — ${path}`,
    );
  }
  return response.json() as Promise<T>;
}

/** Marks a change as coming from this app; the server refuses writes without it (CSRF). */
const WRITE = { "X-CCS-Request": "1" } as const;

export const api = {
  sources: () => get<SourceStatus[]>("/api/sources"),
  devices: () => get<DeviceStatus[]>("/api/devices"),
  saveDevice: async (name: string, edit: DeviceEdit) => {
    const response = await fetch(`/api/devices/${encodeURIComponent(name)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", ...WRITE },
      body: JSON.stringify(edit),
    });
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
      throw new ApiError(response.status, typeof body?.detail === "string" ? body.detail : response.statusText);
    }
    return (await response.json()) as DeviceStatus[];
  },
  spend: () => get<SpendReport>("/api/spend"),
  saveSubscriptions: async (subscriptions: Subscription[]) => {
    const response = await fetch("/api/spend/subscriptions", {
      method: "PUT",
      headers: { "Content-Type": "application/json", ...WRITE },
      body: JSON.stringify(subscriptions),
    });
    if (!response.ok)
      throw new ApiError(response.status, await response.text());
    return (await response.json()) as SpendReport;
  },

  sessions: async (
    params: {
      sources?: string[];
      includeSubagents?: boolean;
      includeApprovalReviews?: boolean;
    } = {},
  ) => {
    const query = new URLSearchParams();
    params.sources?.forEach((s) => query.append("source", s));
    if (params.includeSubagents) query.set("include_subagents", "true");
    if (params.includeApprovalReviews)
      query.set("include_approval_reviews", "true");
    // One request for the whole history: the server answers from its index,
    // and an unchanged listing revalidates as a bodiless 304 via its ETag.
    query.set("limit", "20000");
    return get<SessionSummary[]>(`/api/sessions?${query}`);
  },

  session: (id: string) => get<SessionDetail>(`/api/sessions/${encodeURI(id)}`),

  /** The chat's whole family of agents. */
  family: (id: string) => get<Family>(`/api/sessions/${encodeURI(id)}/family`),

  /** The chat's header and every turn's header. */
  outline: (id: string) =>
    get<ChatOutline>(`/api/sessions/${encodeURI(id)}/outline`),

  /** A page of turns: `start`..`end` (exclusive), or the `last` N. */
  turns: (id: string, range: { start?: number; end?: number; last?: number }) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(range))
      if (value != null) query.set(key, String(value));
    return get<TurnPage>(`/api/sessions/${encodeURI(id)}/turns?${query}`);
  },

  /** Full payload for one elided block, addressed as `<messageIndex>.<blockIndex>`. */
  block: (sessionId: string, ref: string) =>
    get<Block>(`/api/sessions/${encodeURI(sessionId)}/blocks/${ref}`),

  markdown: async (id: string) => {
    const response = await fetch(`/api/sessions/${encodeURI(id)}/markdown`);
    if (!response.ok)
      throw new Error(`${response.status} ${response.statusText}`);
    return response.text();
  },

  search: (params: SearchParams, signal?: AbortSignal) => {
    const query = new URLSearchParams({ q: params.q });
    params.source?.forEach((s) => query.append("source", s));
    if (params.device) query.set("device", params.device);
    if (params.chat) query.set("chat", params.chat);
    if (params.since) query.set("since", params.since);
    if (params.limit) query.set("limit", String(params.limit));
    return get<SearchResponse>(`/api/search?${query}`, signal);
  },

  searchStatus: () => get<SearchStatus>("/api/search/status"),
  stats: () => get<Stats>("/api/stats"),
  timeseries: (params: {
    by: StatsBy;
    metric: StatsMetric;
    days: number;
    bucket: "day" | "week";
    project?: string;
    device?: string;
  }) => {
    const query = new URLSearchParams({
      by: params.by,
      metric: params.metric,
      days: String(params.days),
      bucket: params.bucket,
      tz: String(tzMinutes()),
    });
    if (params.project) query.set("project", params.project);
    if (params.device) query.set("device", params.device);
    return get<Timeseries>(`/api/stats/timeseries?${query}`);
  },
  agentRuns: (days: number) => get<AgentRuns>(`/api/agents?days=${days}`),
  overview: () => get<Overview>(`/api/stats/overview?tz=${tzMinutes()}`),
  projects: () => get<ProjectList>(`/api/projects?tz=${tzMinutes()}`),
  project: (id: string) =>
    get<ProjectDetail>(`/api/projects/${encodeURIComponent(id)}?tz=${tzMinutes()}`),
  delta: () => get<DeltaMatches>("/api/delta"),
  costs: () => get<CostStats>("/api/costs"),
  refreshCosts: async () => {
    const response = await fetch("/api/costs/refresh", { method: "POST", headers: WRITE });
    if (!response.ok)
      throw new Error(`${response.status} ${response.statusText}`);
    return (await response.json()) as CostStats;
  },

  archive: {
    stats: () => get<ArchiveStats>("/api/archive"),
    run: async () => {
      const response = await fetch("/api/archive/run", { method: "POST", headers: WRITE });
      if (!response.ok)
        throw new Error(`${response.status} ${response.statusText}`);
      return (await response.json()) as ArchiveStats;
    },
  },
};
