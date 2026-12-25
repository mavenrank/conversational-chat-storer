/**
 * Start loading a chat when the pointer rests on it, so a click opens it from
 * cache. A short intent delay skips rows the pointer only passes over.
 */

import { useCallback, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { queries } from "./queries";

export const INTENT_MS = 80;
/** The newest turns of very long chats can still be large; prefetch only their outline. */
const MAX_PREFETCH_MESSAGES = 6000;

export function usePrefetchChat(id: string, messageCount: number) {
  const client = useQueryClient();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancel = useCallback(() => {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
  }, []);
  const start = useCallback(() => {
    cancel();
    timer.current = setTimeout(() => {
      timer.current = null;
      void client.prefetchQuery(queries.outline(id)).then(() => {
        const outline = client.getQueryData(queries.outline(id).queryKey);
        if (outline && messageCount <= MAX_PREFETCH_MESSAGES)
          void client.prefetchInfiniteQuery(queries.turns(id, outline.turns.length));
      });
    }, INTENT_MS);
  }, [client, id, messageCount, cancel]);
  return { onPointerEnter: start, onPointerLeave: cancel, onFocus: start };
}
