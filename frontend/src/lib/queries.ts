/**
 * Every server query, in one place, so keys stay consistent with the live
 * invalidation in `live.ts`. Nothing here polls: the server pushes changes.
 */

import { infiniteQueryOptions, keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, isNotFound } from "./api";
import type { SearchParams } from "./types";

export type SessionFilters = {
  sources?: string[];
  includeSubagents?: boolean;
  includeApprovalReviews?: boolean;
};

/** Turns in each older page; the newest page holds the last `TAIL_TURNS`. */
export const TURN_PAGE = 16;
export const TAIL_TURNS = 8;

export function tailRange(total: number) {
  const start = Math.max(0, total - TAIL_TURNS);
  return { start, end: start + 200 };
}

export const queries = {
  sessions: (filters: SessionFilters) =>
    queryOptions({
      queryKey: ["sessions", filters],
      queryFn: () => api.sessions(filters),
    }),
  session: (id: string) =>
    queryOptions({
      queryKey: ["session", id],
      queryFn: () => api.session(id),
      // A missing chat will not reappear by retrying; other failures retry briefly.
      retry: (count, failure) => !isNotFound(failure) && count < 2,
    }),
  // The turn view's queries sit under ["session", id] so a change to the chat
  // invalidates all of them together.
  outline: (id: string) =>
    queryOptions({
      queryKey: ["session", id, "outline"],
      queryFn: () => api.outline(id),
      retry: (count, failure) => !isNotFound(failure) && count < 2,
    }),
  family: (id: string) =>
    queryOptions({
      queryKey: ["session", id, "family"],
      queryFn: () => api.family(id),
      retry: false,
    }),
  firstTurn: (id: string) =>
    queryOptions({
      queryKey: ["session", id, "turns", "first"],
      queryFn: () => api.turns(id, { start: 0, end: 1 }),
    }),
  /**
   * Pages of turns, newest first loaded. The newest page is open-ended (up to
   * 200 turns) so a refetch after new turns arrive picks them up.
   */
  turns: (id: string, total: number) =>
    infiniteQueryOptions({
      queryKey: ["session", id, "turns", "pages"],
      initialPageParam: tailRange(total),
      queryFn: ({ pageParam }) => api.turns(id, pageParam),
      getPreviousPageParam: (first) =>
        first.start > 0
          ? { start: Math.max(0, first.start - TURN_PAGE), end: first.start }
          : undefined,
      // Used by refetches, which walk forward from the oldest loaded page: the
      // rest of the chat comes back as one page.
      getNextPageParam: (last) => {
        const next = last.start + last.turns.length;
        return next < last.total ? { start: next, end: next + 200 } : undefined;
      },
    }),
  sources: () => queryOptions({ queryKey: ["sources"], queryFn: api.sources }),
  devices: () => queryOptions({ queryKey: ["devices"], queryFn: api.devices }),
  stats: () => queryOptions({ queryKey: ["stats"], queryFn: api.stats }),
  // Pages built from the whole index sit under "insights"; any change revalidates them.
  timeseries: (params: Parameters<typeof api.timeseries>[0]) =>
    queryOptions({
      queryKey: ["insights", "timeseries", params],
      queryFn: () => api.timeseries(params),
      placeholderData: keepPreviousData,
    }),
  overview: () =>
    queryOptions({ queryKey: ["insights", "overview"], queryFn: api.overview }),
  agentRuns: (days: number) =>
    queryOptions({
      queryKey: ["insights", "agents", days],
      queryFn: () => api.agentRuns(days),
      placeholderData: keepPreviousData,
    }),
  projects: () =>
    queryOptions({ queryKey: ["insights", "projects"], queryFn: api.projects }),
  project: (id: string) =>
    queryOptions({
      queryKey: ["insights", "project", id],
      queryFn: () => api.project(id),
      retry: (count, failure) => !isNotFound(failure) && count < 2,
    }),
  // Not under "insights": results are cheap to redo and shouldn't refetch on every change.
  search: (params: SearchParams) =>
    queryOptions({
      queryKey: ["search", params],
      queryFn: ({ signal }) => api.search(params, signal),
      enabled: params.q.trim().length >= 2,
      placeholderData: keepPreviousData,
      staleTime: 30_000,
      // While the index is still building, check back for more results.
      refetchInterval: (query) => (query.state.data && !query.state.data.ready ? 5000 : false),
    }),
  searchStatus: () =>
    queryOptions({
      queryKey: ["search", "status"],
      queryFn: api.searchStatus,
      refetchInterval: (query) => (query.state.data && !query.state.data.ready ? 5000 : false),
    }),
  delta: () => queryOptions({ queryKey: ["delta"], queryFn: api.delta }),
  costs: () =>
    queryOptions({
      queryKey: ["costs"],
      queryFn: api.costs,
      // Progress of a pricing pass is the one thing not worth an event per step.
      refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
    }),
  spend: () => queryOptions({ queryKey: ["spend"], queryFn: api.spend }),
  archive: () => queryOptions({ queryKey: ["archive"], queryFn: api.archive.stats }),
};
