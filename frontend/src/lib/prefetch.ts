/**
 * Start loading a chat when the pointer rests on it, so a click opens it from
 * cache. A short intent delay skips rows the pointer only passes over.
 */

import { useCallback, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { queries } from "./queries";

export const INTENT_MS = 80;
/** Very long chats are still sent whole; prefetch them only when asked. */
const MAX_PREFETCH_MESSAGES = 600;

export function usePrefetchChat(id: string, messageCount: number) {
  const client = useQueryClient();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancel = useCallback(() => {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
  }, []);
  const start = useCallback(() => {
    if (messageCount > MAX_PREFETCH_MESSAGES) return;
    cancel();
    timer.current = setTimeout(() => {
      timer.current = null;
      void client.prefetchQuery(queries.session(id));
    }, INTENT_MS);
  }, [client, id, messageCount, cancel]);
  return { onPointerEnter: start, onPointerLeave: cancel, onFocus: start };
}
