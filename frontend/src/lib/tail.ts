/**
 * The chat on screen follows its agent within about half a second: the server
 * streams the turns that changed at the end of the chat (`/tail`), and they
 * are merged into the cached outline and newest page in place.
 */

import { useEffect, useSyncExternalStore } from "react";
import { useQueryClient, type InfiniteData } from "@tanstack/react-query";
import type { ChatOutline, Message, Turn, TurnHeader, TurnPage } from "./types";
import { queries } from "./queries";

export interface TailEvent {
  total: number;
  turns: Turn[];
  messages: Record<string, Message>;
}

/** Chats with a tail open; index events leave their pages alone. */
export const tailed = new Set<string>();

function headerOf(turn: Turn): TurnHeader {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { steps, answer, prompt_ref, ...header } = turn;
  return header;
}

export function mergeOutline(outline: ChatOutline, event: TailEvent): ChatOutline {
  const turns = outline.turns.slice(0, event.total);
  for (const turn of event.turns) turns[turn.index] = headerOf(turn);
  return { ...outline, turns };
}

/** Changed turns replace or extend the newest page; older pages are untouched. */
export function mergePages(
  data: InfiniteData<TurnPage, unknown>,
  event: TailEvent,
): InfiniteData<TurnPage, unknown> {
  if (data.pages.length === 0) return data;
  const pages = data.pages.slice();
  const last = pages[pages.length - 1];
  const turns = last.turns.filter((t) => t.index < event.total);
  for (const turn of event.turns) {
    if (turn.index < last.start) continue;
    const at = turns.findIndex((t) => t.index === turn.index);
    if (at >= 0) turns[at] = turn;
    else turns.push(turn);
  }
  turns.sort((a, b) => a.index - b.index);
  pages[pages.length - 1] = {
    ...last,
    total: event.total,
    turns,
    messages: { ...last.messages, ...event.messages },
  };
  return { ...data, pages };
}

/** Open the tail while `enabled` (the chat is on screen and the page visible). */
export function useChatTail(id: string, enabled: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    const source = new EventSource(`/api/sessions/${encodeURI(id)}/tail`);
    tailed.add(id);
    source.addEventListener("turns", (message) => {
      const event = JSON.parse((message as MessageEvent<string>).data) as TailEvent;
      client.setQueryData(queries.outline(id).queryKey, (old) =>
        old ? mergeOutline(old, event) : old,
      );
      client.setQueryData(
        ["session", id, "turns", "pages"],
        (old: InfiniteData<TurnPage, unknown> | undefined) => (old ? mergePages(old, event) : old),
      );
    });
    // A chat from another machine has no tail (204): stop retrying.
    source.addEventListener("error", () => {
      if (source.readyState === EventSource.CLOSED) tailed.delete(id);
    });
    return () => {
      source.close();
      tailed.delete(id);
    };
  }, [client, id, enabled]);
}

/** False while the browser tab is in the background. */
export function usePageVisible(): boolean {
  return useSyncExternalStore(
    (notify) => {
      document.addEventListener("visibilitychange", notify);
      return () => document.removeEventListener("visibilitychange", notify);
    },
    () => document.visibilityState === "visible",
  );
}
