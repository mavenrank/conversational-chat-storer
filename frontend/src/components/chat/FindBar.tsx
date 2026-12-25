import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, X } from "lucide-react";
import { queries } from "@/lib/queries";
import { PART_LABEL, splitSnippet } from "@/lib/search";
import { Marked } from "@/components/Marked";

/**
 * Find in this chat, from the search index: the list only renders the turns
 * on screen, so the browser's own find can't see the rest.
 */
export function FindBar({
  sessionId,
  onJump,
  onClose,
}: {
  sessionId: string;
  onJump: (turn: number) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => input.current?.focus(), []);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 200);
    return () => clearTimeout(timer);
  }, [text]);

  const { data, isFetching } = useQuery(
    queries.search({ q: query.length >= 3 ? query : "", chat: sessionId, limit: 1 }),
  );
  // One stop per turn, in reading order.
  const hits = useMemo(() => {
    const byTurn = new Map<number, NonNullable<typeof data>["results"][number]["hits"][number]>();
    for (const hit of data?.results[0]?.hits ?? []) if (!byTurn.has(hit.turn)) byTurn.set(hit.turn, hit);
    return [...byTurn.values()].sort((a, b) => a.turn - b.turn);
  }, [data]);
  useEffect(() => setAt(0), [hits]);
  const current = hits[at];
  useEffect(() => {
    if (current) onJump(current.turn);
  }, [current, onJump]);

  const step = (by: number) => hits.length && setAt((i) => (i + by + hits.length) % hits.length);
  const status =
    query.length < 3
      ? text.trim().length > 0
        ? "3+ letters"
        : ""
      : isFetching && !data
        ? "…"
        : hits.length
          ? `Turn ${current.turn + 1} · ${at + 1} of ${hits.length}`
          : "No matches";

  return (
    <div className="absolute right-4 top-2 z-20 w-[min(26rem,calc(100%-2rem))] rounded-lg border border-border bg-background shadow-lg">
      <div className="flex items-center gap-1 px-2 py-1">
        <input
          ref={input}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              step(e.shiftKey ? -1 : 1);
            } else if (e.key === "Escape") {
              e.preventDefault();
              onClose();
            }
          }}
          placeholder="Find in this chat"
          aria-label="Find in this chat"
          className="h-7 min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-none placeholder:text-muted-foreground"
        />
        <span className="shrink-0 text-xs tabular-nums text-muted-foreground" aria-live="polite">
          {status}
        </span>
        <button
          type="button"
          onClick={() => step(-1)}
          disabled={!hits.length}
          aria-label="Previous match"
          className="grid h-6 w-6 place-items-center rounded text-muted-foreground hover:bg-accent disabled:opacity-40"
        >
          <ChevronUp size={14} />
        </button>
        <button
          type="button"
          onClick={() => step(1)}
          disabled={!hits.length}
          aria-label="Next match"
          className="grid h-6 w-6 place-items-center rounded text-muted-foreground hover:bg-accent disabled:opacity-40"
        >
          <ChevronDown size={14} />
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close find"
          className="grid h-6 w-6 place-items-center rounded text-muted-foreground hover:bg-accent"
        >
          <X size={14} />
        </button>
      </div>
      {current && (
        <p
          className={
            "border-t border-border px-2.5 py-1.5 text-xs leading-relaxed text-muted-foreground " +
            (current.part === "work" ? "font-mono" : "")
          }
        >
          <span className="mr-1.5 font-sans font-medium text-foreground">
            {PART_LABEL[current.part] ?? current.part}
          </span>
          <Marked parts={splitSnippet(current.snippet)} />
        </p>
      )}
      {data && !data.ready && (
        <p className="border-t border-border px-2.5 py-1 text-[0.6875rem] text-muted-foreground">
          Still indexing chats; this one may not be covered yet.
        </p>
      )}
    </div>
  );
}
