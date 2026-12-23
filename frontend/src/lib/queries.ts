/**
 * Every server query, in one place, so keys stay consistent with the live
 * invalidation in `live.ts`. Nothing here polls: the server pushes changes.
 */

import { queryOptions } from "@tanstack/react-query";
import { api, isNotFound } from "./api";

export type SessionFilters = {
  sources?: string[];
  includeSubagents?: boolean;
  includeApprovalReviews?: boolean;
};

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
  sources: () => queryOptions({ queryKey: ["sources"], queryFn: api.sources }),
  devices: () => queryOptions({ queryKey: ["devices"], queryFn: api.devices }),
  stats: () => queryOptions({ queryKey: ["stats"], queryFn: api.stats }),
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
