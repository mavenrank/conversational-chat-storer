/**
 * In-app tabs over chats.
 *
 * The URL says which chat is shown (`/chat/<id>`); this store only remembers
 * which chats are open as tabs, in what order, and where each was left (its
 * search params). Persisted, so the working set survives a reload.
 */

import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { SessionSummary } from "./types";

export interface Tab {
  /** Global session id; also the tab's identity, so a chat can't open twice. */
  id: string;
  title: string;
  source: string;
  /** A preview tab is replaced by the next preview; a pinned one stays. */
  preview: boolean;
  /** Search params the tab was last shown with (split pane, turn). */
  search?: Record<string, unknown>;
}

export const MAX_TABS = 12;
/** Chats kept mounted while hidden, so switching back is instant. */
export const KEEP_MOUNTED = 3;

type Opening = Pick<SessionSummary, "id" | "title" | "source">;

interface TabsState {
  tabs: Tab[];
  /** Most recently shown first; drives which hidden tabs stay mounted. */
  recent: string[];
  open: (chat: Opening, pin?: boolean) => void;
  shown: (id: string, search?: Record<string, unknown>) => void;
  close: (id: string) => string | null;
  closeOthers: (id: string) => void;
  pin: (id: string) => void;
  retitle: (titles: Map<string, string>) => void;
}

/** `/chat/<encoded id>` is the stable link other apps (Delta) use to open a chat. */
export function chatPath(id: string | null): string {
  return id ? `/chat/${encodeURIComponent(id)}` : "/";
}

/** Source of an id such as `claude:…` or `@friday-mba/codex:…`. */
export function sourceOf(id: string): string {
  return id.replace(/^@[^/]+\//, "").split(":")[0];
}

export const useTabs = create<TabsState>()(
  persist(
    (set, get) => ({
      tabs: [],
      recent: [],
      open: (chat, pin = false) =>
        set((state) => {
          const existing = state.tabs.find((t) => t.id === chat.id);
          if (existing) {
            if (!pin || !existing.preview) return state;
            return {
              tabs: state.tabs.map((t) =>
                t.id === chat.id ? { ...t, preview: false } : t,
              ),
            };
          }
          const fresh: Tab = {
            id: chat.id,
            title: chat.title || chat.id,
            source: chat.source,
            preview: !pin,
          };
          // A new preview replaces the outgoing preview rather than stacking up.
          const kept = pin ? state.tabs : state.tabs.filter((t) => !t.preview);
          return { tabs: [...kept, fresh].slice(-MAX_TABS) };
        }),
      shown: (id, search) =>
        set((state) => {
          const tabs = state.tabs.some((t) => t.id === id)
            ? state.tabs.map((t) => (t.id === id ? { ...t, search } : t))
            : // Opened from a link: pin it, the title arrives with the listing.
              [
                ...state.tabs,
                { id, title: id, source: sourceOf(id), preview: false, search },
              ].slice(-MAX_TABS);
          const recent = [id, ...state.recent.filter((r) => r !== id)].slice(
            0,
            MAX_TABS,
          );
          return { tabs, recent };
        }),
      close: (id) => {
        const { tabs, recent } = get();
        const index = tabs.findIndex((t) => t.id === id);
        if (index === -1) return null;
        const rest = tabs.filter((t) => t.id !== id);
        set({ tabs: rest, recent: recent.filter((r) => r !== id) });
        // Prefer the tab to the right, matching browser behaviour.
        return rest[index]?.id ?? rest[index - 1]?.id ?? null;
      },
      closeOthers: (id) =>
        set((state) => ({
          tabs: state.tabs
            .filter((t) => t.id === id)
            .map((t) => ({ ...t, preview: false })),
          recent: [id],
        })),
      pin: (id) =>
        set((state) => ({
          tabs: state.tabs.map((t) =>
            t.id === id ? { ...t, preview: false } : t,
          ),
        })),
      retitle: (titles) =>
        set((state) => {
          let changed = false;
          const tabs = state.tabs.map((t) => {
            const title = titles.get(t.id);
            if (!title || title === t.title) return t;
            changed = true;
            return { ...t, title };
          });
          return changed ? { tabs } : state;
        }),
    }),
    {
      name: "ccsweb.tabs.v2",
      version: 2,
      partialize: (state) => ({ tabs: state.tabs, recent: state.recent }),
      // The first version kept `{tabs, activeId}` under another key.
      migrate: (persisted) => persisted as TabsState,
    },
  ),
);

/** Carry tabs over from the store the app used before routing. */
export function migrateOldTabs() {
  const raw = localStorage.getItem("ccsweb.tabs.v1");
  if (!raw) return;
  try {
    const old = JSON.parse(raw) as { tabs?: Tab[]; activeId?: string | null };
    if (Array.isArray(old.tabs) && useTabs.getState().tabs.length === 0)
      useTabs.setState({
        tabs: old.tabs.slice(-MAX_TABS),
        recent: old.activeId ? [old.activeId] : [],
      });
  } catch {
    // Unreadable: start fresh.
  }
  localStorage.removeItem("ccsweb.tabs.v1");
}
