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
import { tailed } from "./tail";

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
  "insights",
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

export function applyIndexEvent(
  client: QueryClient,
  event: IndexEvent,
  parts: { listings?: boolean; chats?: boolean } = {},
) {
  const { listings = true, chats = true } = parts;
  if (listings)
    for (const key of LISTINGS) client.invalidateQueries({ queryKey: [key] });
  if (!chats) return;
  if (event.changed === null) {
    // Reconnected: anything may have changed while the stream was down.
    client.invalidateQueries({ queryKey: ["session"] });
    return;
  }
  for (const id of event.changed)
    client.invalidateQueries({
      queryKey: ["session", id],
      // A chat on screen gets its new turns from its tail (lib/tail.ts).
      predicate: (query) => !(tailed.has(id) && query.queryKey[2] === "turns"),
    });
}

/**
 * Events are merged before they are applied. Listings revalidate cheaply (a
 * 304 when nothing they show changed), so they follow quickly. An open chat is
 * refetched whole, so a busy agent costs one refetch per window instead of one
 * per write.
 */
export const LISTING_BATCH_MS = 300;
export const CHAT_BATCH_MS = 1500;

/** Merges index events; `null` changes (refetch all) win over any id list. */
export function mergeEvents(a: IndexEvent | null, b: IndexEvent): IndexEvent {
  if (!a) return b;
  const changed =
    a.changed === null || b.changed === null
      ? null
      : [...new Set([...a.changed, ...b.changed])];
  return { ...b, changed };
}

type Wire =
  | { type: "index"; event: IndexEvent }
  | { type: "status"; connected: boolean };

/**
 * One event stream per browser, not per tab. The tab holding the
 * `ccsweb-live` lock opens the stream and relays every event to the others
 * over a BroadcastChannel; when that tab closes, the lock passes to another
 * tab, which opens its own stream (whose first event says "refetch all", so
 * nothing is missed in between). Browsers without locks or channels fall back
 * to one stream per tab.
 */
function subscribe(onEvent: (event: IndexEvent) => void): () => void {
  const open = (relay?: BroadcastChannel) => {
    const source = new EventSource("/api/events");
    const status = (connected: boolean) => {
      publish({ connected });
      relay?.postMessage({ type: "status", connected } satisfies Wire);
    };
    source.addEventListener("open", () => status(true));
    source.addEventListener("error", () => status(false));
    source.addEventListener("index", (message) => {
      const event = JSON.parse((message as MessageEvent<string>).data) as IndexEvent;
      onEvent(event);
      relay?.postMessage({ type: "index", event } satisfies Wire);
    });
    return () => source.close();
  };

  if (!("locks" in navigator) || typeof BroadcastChannel === "undefined") return open();

  const channel = new BroadcastChannel("ccsweb-live");
  channel.onmessage = (message: MessageEvent<Wire>) => {
    if (message.data.type === "index") onEvent(message.data.event);
    else publish({ connected: message.data.connected });
  };
  const stop = new AbortController();
  let release: () => void = () => {};
  navigator.locks
    .request("ccsweb-live", { signal: stop.signal }, () => {
      const close = open(channel);
      return new Promise<void>((resolve) => {
        release = () => {
          close();
          resolve();
        };
      });
    })
    .catch(() => {
      /* aborted while waiting: another tab is the leader */
    });
  return () => {
    stop.abort();
    release();
    channel.close();
  };
}

/** Mount once, near the root. */
export function useLiveIndex() {
  const client = useQueryClient();
  useEffect(() => {
    // Two windows over the same events: listings follow fast, chats slower.
    const windows = [
      { ms: LISTING_BATCH_MS, parts: { listings: true, chats: false } },
      { ms: CHAT_BATCH_MS, parts: { listings: false, chats: true } },
    ].map((w) => ({
      ...w,
      pending: null as IndexEvent | null,
      timer: null as ReturnType<typeof setTimeout> | null,
      last: 0,
    }));
    // A hidden tab refetches nothing: it keeps what changed and catches up,
    // once, when it is shown again.
    const flush = (w: (typeof windows)[number]) => {
      w.timer = null;
      if (document.hidden) return;
      w.last = Date.now();
      if (w.pending) applyIndexEvent(client, w.pending, w.parts);
      w.pending = null;
    };
    const schedule = (w: (typeof windows)[number]) => {
      if (w.timer !== null || !w.pending) return;
      w.timer = setTimeout(() => flush(w), Math.max(0, w.last + w.ms - Date.now()));
    };
    const unsubscribe = subscribe((event) => {
      publish({ connected: true, indexing: event.indexing });
      for (const w of windows) {
        w.pending = mergeEvents(w.pending, event);
        if (!document.hidden) schedule(w);
      }
    });
    const shown = () => {
      if (!document.hidden) for (const w of windows) schedule(w);
    };
    document.addEventListener("visibilitychange", shown);
    return () => {
      unsubscribe();
      document.removeEventListener("visibilitychange", shown);
      for (const w of windows) if (w.timer !== null) clearTimeout(w.timer);
    };
  }, [client]);
}
