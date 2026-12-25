/**
 * Recently viewed chats, newest first. There are no tabs: the sidebar picks
 * the chat, the URL says which one is shown, and the last few stay mounted
 * (hidden) so going back to one is instant and keeps its scroll position.
 * Only ids and view options are kept; titles always come from the live
 * listing, so a renamed chat never shows a stale name.
 */

import { create } from "zustand";
import { persist } from "zustand/middleware";

export interface Recent {
  id: string;
  /** Search params the chat was last shown with (split pane). */
  search?: Record<string, unknown>;
}

/** Chats kept mounted while hidden. */
export const KEEP_MOUNTED = 4;
const REMEMBERED = 20;

interface RecentState {
  recent: Recent[];
  shown: (id: string, search?: Record<string, unknown>) => void;
  forget: (id: string) => void;
}

/** `/chat/<encoded id>` is the stable link other apps (Delta) use to open a chat. */
export function chatPath(id: string | null): string {
  return id ? `/chat/${encodeURIComponent(id)}` : "/";
}

export const useRecent = create<RecentState>()(
  persist(
    (set) => ({
      recent: [],
      shown: (id, search) =>
        set((state) => ({
          recent: [{ id, search }, ...state.recent.filter((r) => r.id !== id)].slice(0, REMEMBERED),
        })),
      forget: (id) => set((state) => ({ recent: state.recent.filter((r) => r.id !== id) })),
    }),
    { name: "ccsweb.recent.v1", version: 1 },
  ),
);

/** Where a chat was left: its split pane, if any. */
export function savedSearch(id: string): Record<string, unknown> {
  return useRecent.getState().recent.find((r) => r.id === id)?.search ?? {};
}

/** Tabs from older versions become the recent list, once. */
export function migrateOldTabs() {
  for (const key of ["ccsweb.tabs.v1", "ccsweb.tabs.v2"]) {
    const raw = localStorage.getItem(key);
    if (!raw) continue;
    try {
      const parsed = JSON.parse(raw) as { state?: { recent?: string[] } };
      const ids = parsed.state?.recent ?? [];
      if (ids.length && useRecent.getState().recent.length === 0)
        useRecent.setState({ recent: ids.slice(0, REMEMBERED).map((id) => ({ id })) });
    } catch {
      // Unreadable: start fresh.
    }
    localStorage.removeItem(key);
  }
}
