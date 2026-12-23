/** Opening chats: in this tab, as a pinned tab, or in a new browser tab. */

import { useCallback } from "react";
import { useNavigate } from "@tanstack/react-router";
import { chatPath, useTabs } from "./tabs";
import type { SessionSummary } from "./types";

type Opening = Pick<SessionSummary, "id" | "title" | "source">;

/** Ctrl/Cmd-click and middle-click open a real browser tab, like any link. */
export function wantsNewBrowserTab(event?: {
  ctrlKey?: boolean;
  metaKey?: boolean;
  button?: number;
}) {
  return Boolean(event && (event.ctrlKey || event.metaKey || event.button === 1));
}

export function useOpenChat() {
  const navigate = useNavigate();
  return useCallback(
    (
      chat: Opening,
      options: { pin?: boolean; event?: { ctrlKey?: boolean; metaKey?: boolean; button?: number } } = {},
    ) => {
      if (wantsNewBrowserTab(options.event)) {
        window.open(chatPath(chat.id), "_blank", "noopener");
        return;
      }
      const store = useTabs.getState();
      store.open(chat, options.pin);
      const saved = store.tabs.find((t) => t.id === chat.id)?.search;
      void navigate({
        to: "/chat/$chatId",
        params: { chatId: chat.id },
        search: (saved ?? {}) as ChatSearch,
      });
    },
    [navigate],
  );
}

export interface ChatSearch {
  /** A child chat shown beside this one (subagent, approval review). */
  split?: string;
  /** Scroll to this turn (0-based) when the chat opens. */
  turn?: number;
}
