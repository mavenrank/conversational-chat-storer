/**
 * The query cache survives reloads in IndexedDB, so the history list and open
 * chats paint from disk at once. The first live event after loading says
 * "refetch all", and unchanged data comes back as bodiless 304s.
 */

import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import type { Query } from "@tanstack/react-query";
import { del, get, set } from "idb-keyval";
import { KEEP_MOUNTED, useRecent } from "./recent";

export const persister = createAsyncStoragePersister({
  storage: {
    getItem: (key) => get<string>(key).then((value) => value ?? null),
    setItem: (key, value) => set(key, value),
    removeItem: (key) => del(key),
  },
  key: "ccsweb.queries.v2",
  // The whole cache is serialised on each save; live chats change often.
  throttleTime: 5000,
});

// v1 was written before fleet chats were purged and may still hold their
// listings or turns: delete it outright rather than leave it to expire.
void del("ccsweb.queries.v1").catch(() => {});

/** Bump when a response shape changes, so old copies are dropped. */
export const CACHE_BUSTER = "purge-1";
export const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

const LISTINGS = new Set(["sessions", "sources", "devices", "stats", "delta", "spend", "archive"]);

/** Listings, plus the outline and loaded turns of the last few chats viewed. */
export function shouldPersist(query: Query): boolean {
  if (query.state.status !== "success") return false;
  const [head, id, part] = query.queryKey as [string, string?, string?];
  if (LISTINGS.has(head)) return true;
  // The overview and the projects table paint from disk too; they are small.
  if (head === "insights") return id === "overview" || id === "projects";
  if (head !== "session" || !id || !part) return false;
  if (!useRecent.getState().recent.slice(0, KEEP_MOUNTED).some((r) => r.id === id)) return false;
  // Only the newest page: a chat read far back can hold megabytes of turns,
  // and the whole cache is rewritten on every save.
  const data = query.state.data as { pages?: unknown[] } | undefined;
  return !data?.pages || data.pages.length === 1;
}
