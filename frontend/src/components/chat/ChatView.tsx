import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { FileQuestion, RotateCw } from "lucide-react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { isNotFound } from "@/lib/api";
import type { Message, Turn } from "@/lib/types";
import { ChatHeader, Notice, TranscriptSkeleton } from "../TranscriptView";
import { TurnView } from "./TurnView";

/**
 * A chat as turns: the prompt, one line for the work, the answer.
 *
 * Opens at the newest turns and loads older pages as the reader scrolls up.
 * The first turn is loaded separately and always sits at the top, so the
 * chat's opening prompt is one scroll away however long the chat is.
 */
export function ChatView({
  sessionId,
  compact = false,
  onOpenSubagent,
  showApprovalReviews = false,
  onClose,
}: {
  sessionId: string;
  compact?: boolean;
  onOpenSubagent?: (id: string, title: string, isApprovalReview?: boolean) => void;
  showApprovalReviews?: boolean;
  onClose?: () => void;
}) {
  const outline = useQuery(queries.outline(sessionId));
  const total = outline.data?.turns.length ?? 0;
  const pages = useInfiniteQuery({
    ...queries.turns(sessionId, total),
    enabled: Boolean(outline.data),
  });
  const earliest = pages.data?.pages[0]?.start ?? 0;
  const first = useQuery({
    ...queries.firstTurn(sessionId),
    enabled: Boolean(pages.data) && earliest > 0,
  });

  const { turns, messages } = useMemo(() => {
    const merged: Record<string, Message> = {};
    const list: Turn[] = [];
    const seen = new Set<number>();
    for (const page of pages.data?.pages ?? []) {
      Object.assign(merged, page.messages);
      for (const turn of page.turns)
        if (!seen.has(turn.index)) {
          seen.add(turn.index);
          list.push(turn);
        }
    }
    if (first.data) Object.assign(merged, first.data.messages);
    return { turns: list, messages: merged };
  }, [pages.data, first.data]);

  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  const opened = useRef(false);
  const anchor = useRef<{ turn: string; top: number } | null>(null);

  // Open at the bottom, once the newest turns are in.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el || opened.current || turns.length === 0) return;
    el.scrollTop = el.scrollHeight;
    opened.current = true;
  }, [turns.length]);

  // Keep the reader's place when older turns land above.
  useLayoutEffect(() => {
    const el = scroller.current;
    const saved = anchor.current;
    if (!el || !saved) return;
    const node = el.querySelector<HTMLElement>(`[data-turn="${saved.turn}"]`);
    if (node) el.scrollTop += node.getBoundingClientRect().top - saved.top;
    anchor.current = null;
  }, [earliest]);

  // Follow the end while the reader is there: content grows as Markdown and
  // images settle, and as a running chat writes new steps.
  useEffect(() => {
    const el = scroller.current;
    const inner = content.current;
    if (!el || !inner) return;
    const observer = new ResizeObserver(() => {
      if (atBottom.current && opened.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(inner);
    return () => observer.disconnect();
  }, [outline.data]);

  const loadEarlier = useCallback(() => {
    const el = scroller.current;
    if (!el || !pages.hasPreviousPage || pages.isFetchingPreviousPage) return;
    // Hold still the first loaded turn the reader can see. When none is on
    // screen yet (the reader is up at the first turn), new turns simply land
    // below the divider.
    const view = el.getBoundingClientRect();
    const seen = [...el.querySelectorAll<HTMLElement>(".page-turns > [data-turn]")].find(
      (node) => node.getBoundingClientRect().bottom > view.top,
    );
    const top = seen?.getBoundingClientRect().top;
    anchor.current =
      seen && top !== undefined && top < view.bottom ? { turn: seen.dataset.turn!, top } : null;
    void pages.fetchPreviousPage();
  }, [pages]);

  if (outline.isLoading) return <TranscriptSkeleton />;
  if (isNotFound(outline.error))
    return (
      <Notice>
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <FileQuestion size={28} className="text-muted-foreground/70" />
          <p className="text-sm font-medium text-foreground">
            This chat is no longer in your history
          </p>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-accent"
            >
              Close tab
            </button>
          )}
        </div>
      </Notice>
    );
  if (outline.error || !outline.data)
    return (
      <Notice>
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <p className="text-sm font-medium text-destructive">Could not load this chat</p>
          <p className="break-all text-xs">{String(outline.error ?? "No data")}</p>
          <button
            type="button"
            onClick={() => outline.refetch()}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-accent"
          >
            <RotateCw size={12} className={outline.isFetching ? "animate-spin" : ""} />
            Try again
          </button>
        </div>
      </Notice>
    );

  const data = outline.data.session;
  const firstTurn = earliest > 0 ? first.data?.turns[0] : undefined;
  const hidden = Math.max(0, earliest - 1);

  return (
    <section className="transcript flex h-full min-w-0 flex-col" aria-label={data.title}>
      <ChatHeader
        data={data}
        compact={compact}
        onOpenSubagent={onOpenSubagent}
        showApprovalReviews={showApprovalReviews}
      />
      <div
        ref={scroller}
        onScroll={(event) => {
          const el = event.currentTarget;
          atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          // Load older turns before the reader reaches them.
          const gap = el.querySelector<HTMLElement>("[data-gap]");
          if (gap && opened.current && gap.getBoundingClientRect().bottom > el.getBoundingClientRect().top - 1200)
            loadEarlier();
        }}
        className="min-h-0 min-w-0 flex-1 overflow-y-auto overflow-x-hidden [overflow-anchor:none]"
      >
        <div ref={content} className="mx-auto w-full max-w-[48rem] px-5 pb-12">
          {total === 0 && <Notice>No prompts in this chat yet</Notice>}
          {firstTurn && (
            <TurnView
              turn={firstTurn}
              messages={messages}
              sessionId={sessionId}
              onOpenSubagent={onOpenSubagent}
            />
          )}
          {earliest > 0 && (
            <div data-gap className="my-6 flex items-center gap-3 text-xs text-muted-foreground">
              <span className="h-px flex-1 bg-border" />
              {hidden > 0 ? (
                <button
                  type="button"
                  onClick={loadEarlier}
                  disabled={pages.isFetchingPreviousPage}
                  className="rounded-md px-2 py-1 hover:bg-accent hover:text-foreground disabled:opacity-60"
                >
                  {pages.isFetchingPreviousPage
                    ? "Loading earlier turns…"
                    : `${hidden} earlier ${hidden === 1 ? "turn" : "turns"}`}
                </button>
              ) : null}
              <span className="h-px flex-1 bg-border" />
            </div>
          )}
          <div className="page-turns">
            {pages.isLoading && <div className="py-8 text-center text-xs text-muted-foreground">Loading…</div>}
            {turns.map((turn) =>
              turn.index === 0 && firstTurn ? null : (
                <TurnView
                  key={turn.index}
                  turn={turn}
                  messages={messages}
                  sessionId={sessionId}
                  onOpenSubagent={onOpenSubagent}
                />
              ),
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
