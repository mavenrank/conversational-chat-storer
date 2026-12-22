/** Typed API client. One function per endpoint, no client-side caching here — that is TanStack Query's job. */

import type {
  ArchiveResult,
  ArchiveStats,
  Block,
  SearchHit,
  SessionDetail,
  SessionSummary,
  SourceStatus,
  Stats,
  CostStats,
  DeviceStatus,
  SpendReport,
  Subscription,
} from "./types";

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

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${response.status} ${response.statusText} — ${path}`,
    );
  }
  return response.json() as Promise<T>;
}

export const api = {
  sources: () => get<SourceStatus[]>("/api/sources"),
  devices: () => get<DeviceStatus[]>("/api/devices"),
  spend: () => get<SpendReport>("/api/spend"),
  saveSubscriptions: async (subscriptions: Subscription[]) => {
    const response = await fetch("/api/spend/subscriptions", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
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
    // The server's default page holds only 200 chats. Keep fetching rather
    // than silently dropping older history from the sidebar and its search.
    const pageSize = 1000;
    query.set("limit", String(pageSize));
    const sessions = new Map<string, SessionSummary>();
    for (let offset = 0; ; offset += pageSize) {
      query.set("offset", String(offset));
      const page = await get<SessionSummary[]>(`/api/sessions?${query}`);
      page.forEach((session) => sessions.set(session.id, session));
      if (page.length < pageSize) return [...sessions.values()];
    }
  },

  session: (id: string) => get<SessionDetail>(`/api/sessions/${encodeURI(id)}`),

  /** Full payload for one elided block, addressed as `<messageIndex>.<blockIndex>`. */
  block: (sessionId: string, ref: string) =>
    get<Block>(`/api/sessions/${encodeURI(sessionId)}/blocks/${ref}`),

  markdown: async (id: string) => {
    const response = await fetch(`/api/sessions/${encodeURI(id)}/markdown`);
    if (!response.ok)
      throw new Error(`${response.status} ${response.statusText}`);
    return response.text();
  },

  search: (query: string) =>
    get<SearchHit[]>(`/api/search?q=${encodeURIComponent(query)}`),

  stats: () => get<Stats>("/api/stats"),
  costs: () => get<CostStats>("/api/costs"),
  refreshCosts: async () => {
    const response = await fetch("/api/costs/refresh", { method: "POST" });
    if (!response.ok)
      throw new Error(`${response.status} ${response.statusText}`);
    return (await response.json()) as CostStats;
  },

  archive: {
    stats: () => get<ArchiveStats>("/api/archive"),
    sessions: () => get<SessionSummary[]>("/api/archive/sessions"),
    run: async () => {
      const response = await fetch("/api/archive/run", { method: "POST" });
      if (!response.ok)
        throw new Error(`${response.status} ${response.statusText}`);
      return (await response.json()) as ArchiveResult;
    },
  },
};
