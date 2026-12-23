/**
 * Live updates without polling.
 *
 * The API keeps an index of every chat current in the background and pushes an
 * `index` event over SSE whenever anything in it changes. Each event names the
 * chats that changed, so only those transcripts are refetched; listings are
 * revalidated with ETags and usually come back as an empty 304.
 */

import { useEffect, useSyncExternalStore } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";

/** Queries that summarise the whole index; any change can affect them. */
const LISTINGS = [
  "sessions",
  "delta",
  "stats",
  "sources",
  "devices",
  "costs",
  "spend",
  "archive",
];

export type IndexEvent = {
  version: number;
  /** Ids that changed since the previous event; `null` means "refetch everything". */
  changed: string[] | null;
  /** True until this server has read every local source once since starting. */
  indexing: boolean;
};

// Optimistic, so a normal page load does not flash "Reconnecting".
let state = { connected: true, indexing: false };
const subscribers = new Set<() => void>();

function publish(next: Partial<typeof state>) {
  state = { ...state, ...next };
  subscribers.forEach((notify) => notify());
}

/** Whether the live stream is up, and whether the server is still indexing. */
export function useLiveStatus() {
  return useSyncExternalStore(
    (notify) => {
      subscribers.add(notify);
      return () => subscribers.delete(notify);
    },
    () => state,
  );
}

export function applyIndexEvent(client: QueryClient, event: IndexEvent) {
  for (const key of LISTINGS) client.invalidateQueries({ queryKey: [key] });
  if (event.changed === null) {
    // Reconnected: anything may have changed while the stream was down.
    client.invalidateQueries({ queryKey: ["session"] });
    return;
  }
  for (const id of event.changed)
    client.invalidateQueries({ queryKey: ["session", id] });
}

/**
 * A chat being written changes every second or so. Events are merged and
 * applied at most this often, so a busy agent costs one refetch per window
 * instead of one per write.
 */
export const BATCH_MS = 1500;

/** Merges index events; `null` changes (refetch all) win over any id list. */
export function mergeEvents(a: IndexEvent | null, b: IndexEvent): IndexEvent {
  if (!a) return b;
  const changed =
    a.changed === null || b.changed === null
      ? null
      : [...new Set([...a.changed, ...b.changed])];
  return { ...b, changed };
}

/** Mount once, near the root. */
export function useLiveIndex() {
  const client = useQueryClient();
  useEffect(() => {
    let pending: IndexEvent | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let lastFlush = 0;
    const flush = () => {
      timer = null;
      lastFlush = Date.now();
      if (pending) applyIndexEvent(client, pending);
      pending = null;
    };
    const source = new EventSource("/api/events");
    source.addEventListener("open", () => publish({ connected: true }));
    source.addEventListener("error", () => publish({ connected: false }));
    source.addEventListener("index", (message) => {
      const event = JSON.parse(
        (message as MessageEvent<string>).data,
      ) as IndexEvent;
      publish({ connected: true, indexing: event.indexing });
      pending = mergeEvents(pending, event);
      if (timer === null)
        timer = setTimeout(
          flush,
          Math.max(0, lastFlush + BATCH_MS - Date.now()),
        );
    });
    return () => {
      source.close();
      if (timer !== null) clearTimeout(timer);
    };
  }, [client]);
}
