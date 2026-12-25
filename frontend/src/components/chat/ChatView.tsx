import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { LegendList, type LegendListRef } from "@legendapp/list/react";
import { ArrowRightLeft, FileQuestion, RotateCw } from "lucide-react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useOpenChat } from "@/lib/navigation";
import { lastModel, modelLabel, realModels } from "@/lib/models";
import type { SessionSummary, SourceId } from "@/lib/types";
import { SOURCE_STYLE } from "@/lib/sources";
import { parseTimestamp } from "@/lib/format";
import { SourceIcon } from "../SourceIcon";
import { queries } from "@/lib/queries";
import { useChatTail, usePageVisible } from "@/lib/tail";
import { isNotFound } from "@/lib/api";
import type { Message, Turn } from "@/lib/types";
import { ChatHeader, Notice, TranscriptSkeleton } from "../TranscriptView";
import { TurnView } from "./TurnView";
import { MessageView } from "../MessageView";
import { Minimap } from "./Minimap";
import { FindBar } from "./FindBar";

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
  initialTurn,
  layout = "turns",
}: {
  sessionId: string;
  /** Turns (prompt, work, answer) or every record as stored, from the same pages. */
  layout?: "turns" | "records";
  /** Open at this turn instead of the newest. */
  initialTurn?: number;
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
  // The first turn sits in the list's header while older pages are unloaded.
  const firstTurn = earliest > 0 ? first.data?.turns[0] : undefined;
  const shown = useMemo(
    () => (earliest > 0 ? turns.filter((t) => t.index !== 0) : turns),
    [turns, earliest],
  );

  // Follow the agent while this chat is on screen.
  const visible = usePageVisible();
  useChatTail(sessionId, visible && Boolean(pages.data));

  const list = useRef<LegendListRef>(null);
  const loadEarlier = useCallback(() => {
    if (pages.hasPreviousPage && !pages.isFetchingPreviousPage) void pages.fetchPreviousPage();
  }, [pages]);

  // `?turn=` and the minimap: load back to the turn, then scroll to it.
  const [target, setTarget] = useState<number | undefined>(initialTurn);
  useEffect(() => setTarget(initialTurn), [initialTurn]);

  // Ctrl+F finds in the chat: the list only renders what's on screen.
  const [finding, setFinding] = useState(false);
  useEffect(() => {
    if (compact) return;
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f") {
        event.preventDefault();
        setFinding(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [compact]);
  useEffect(() => {
    if (target === undefined || !pages.data) return;
    if (target === 0 && earliest > 0) {
      void list.current?.scrollToOffset({ offset: 0, animated: false });
      setTarget(undefined);
      return;
    }
    if (target < earliest) {
      if (!pages.isFetchingPreviousPage) void pages.fetchPreviousPage();
      return;
    }
    const index = shown.findIndex((t) => t.index === target);
    if (index >= 0)
      void list.current?.scrollToIndex({ index, animated: false, viewPosition: 0 });
    setTarget(undefined);
  }, [target, earliest, pages, shown]);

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
              Back to chats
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
  const hidden = Math.max(0, earliest - 1);
  const headers = outline.data.turns;
  /** The model the previous turn ended on, when this turn starts on another. */
  const switchedFrom = (index: number) => {
    const before = index > 0 ? lastModel(realModels(headers[index - 1]?.models ?? [])) : undefined;
    const now = realModels(headers[index]?.models ?? [])[0];
    return before && now && before !== now && modelLabel(before) !== modelLabel(now)
      ? before
      : undefined;
  };

  const header = (
    <div className="mx-auto w-full max-w-[48rem] px-5">
      <ThreadSwitches session={data} side="before" />
      {firstTurn &&
        (layout === "records" ? (
          <Records turn={firstTurn} messages={messages} sessionId={sessionId} onOpenSubagent={onOpenSubagent} />
        ) : (
          <TurnView
            turn={firstTurn}
            messages={messages}
            sessionId={sessionId}
            onOpenSubagent={onOpenSubagent}
          />
        ))}
      {earliest > 0 && (
        <div className="my-6 flex items-center gap-3 text-xs text-muted-foreground">
          <span className="h-px flex-1 bg-border" />
          {hidden > 0 && (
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
          )}
          <span className="h-px flex-1 bg-border" />
        </div>
      )}
    </div>
  );

  return (
    <section className="transcript flex h-full min-w-0 flex-col" aria-label={data.title}>
      <ChatHeader
        data={data}
        compact={compact}
        onOpenSubagent={onOpenSubagent}
        showApprovalReviews={showApprovalReviews}
        onFind={() => setFinding(true)}
      />
      <div className="relative min-h-0 min-w-0 flex-1">
        {finding && (
          <FindBar sessionId={sessionId} onJump={setTarget} onClose={() => setFinding(false)} />
        )}
        {total === 0 ? (
          <Notice>No prompts in this chat yet</Notice>
        ) : pages.isLoading ? (
          <div className="py-8 text-center text-xs text-muted-foreground">Loading…</div>
        ) : (
          <LegendList
            ref={list}
            data={shown}
            keyExtractor={(turn) => String(turn.index)}
            renderItem={({ item }) =>
              layout === "records" ? (
                <div className="mx-auto w-full max-w-[60rem]">
                  <Records
                    turn={item}
                    messages={messages}
                    sessionId={sessionId}
                    onOpenSubagent={onOpenSubagent}
                  />
                </div>
              ) : (
              <div className="mx-auto w-full max-w-[48rem] px-5">
                <TurnView
                  turn={item}
                  messages={messages}
                  sessionId={sessionId}
                  onOpenSubagent={onOpenSubagent}
                  switchedFrom={switchedFrom(item.index)}
                />
              </div>
              )
            }
            extraData={messages}
            ListHeaderComponent={header}
            ListFooterComponent={
              <div className="mx-auto w-full max-w-[48rem] px-5 pb-12">
                <ThreadSwitches session={data} side="after" />
              </div>
            }
            estimatedItemSize={320}
            initialScrollAtEnd={initialTurn === undefined}
            maintainScrollAtEnd
            maintainScrollAtEndThreshold={0.1}
            maintainVisibleContentPosition
            onStartReached={loadEarlier}
            onStartReachedThreshold={1.5}
            recycleItems={false}
            style={{ height: "100%", overflowX: "hidden" }}
          />
        )}
        <Minimap
          turns={outline.data.turns}
          onJump={(index) => setTarget(index)}
        />
      </div>
    </section>
  );
}

/** A listed chat from any history listing already in memory. */
function useListed(ids: readonly string[]): SessionSummary[] {
  const client = useQueryClient();
  const found: SessionSummary[] = [];
  for (const [, rows] of client.getQueriesData<SessionSummary[]>({ queryKey: ["sessions"] })) {
    for (const row of rows ?? []) if (ids.includes(row.id) && !found.includes(row)) found.push(row);
  }
  return ids.map((id) => found.find((row) => row.id === id)).filter((r): r is SessionSummary => !!r);
}

/**
 * When a T3 Code thread switched provider (Claude to Codex, say), each tool
 * kept its own transcript. The switch is marked where it happened: at the
 * top for the transcripts before this one, at the end for those after.
 */
function ThreadSwitches({ session, side }: { session: SessionSummary; side: "before" | "after" }) {
  const openChat = useOpenChat();
  const others = useListed(session.thread_chats ?? []);
  const started = session.created_at ? parseTimestamp(session.created_at).getTime() : 0;
  const shown = others.filter((other) => {
    const at = other.created_at ? parseTimestamp(other.created_at).getTime() : 0;
    return side === "before" ? at < started : at >= started;
  });
  if (shown.length === 0) return null;
  return (
    <div className={side === "before" ? "pt-4" : "pt-2"}>
      {shown.map((other) => (
        <button
          key={other.id}
          type="button"
          onClick={(event) => openChat(other, { event })}
          className="flex w-full items-center gap-2 py-1.5 text-[0.6875rem] text-muted-foreground hover:text-foreground"
          title={other.title}
        >
          <span className="h-px flex-1 bg-border/70" />
          <ArrowRightLeft size={12} />
          <SourceIcon source={other.source as SourceId} className="h-3 w-3" />
          {side === "before" ? "Continued from" : "Continued in"} {SOURCE_STYLE[other.source].label}
          {other.models[0] ? ` (${modelLabel(other.models[0])})` : ""}
          <span className="h-px flex-1 bg-border/70" />
        </button>
      ))}
    </div>
  );
}

/** Every record a turn covers, as stored: the "every record" layout. */
function Records({
  turn,
  messages,
  sessionId,
  onOpenSubagent,
}: {
  turn: Turn;
  messages: Record<string, Message>;
  sessionId: string;
  onOpenSubagent?: (id: string, title: string) => void;
}) {
  const rows: [number, Message][] = [];
  for (let index = turn.first; index <= turn.last; index++) {
    const message = messages[index];
    if (message) rows.push([index, message]);
  }
  return (
    <>
      {rows.map(([index, message], k) => (
        <MessageView
          key={index}
          message={message}
          messageIndex={index}
          sessionId={sessionId}
          continued={k > 0 && rows[k - 1][1].role === message.role && message.role !== "user"}
          onOpenSubagent={onOpenSubagent}
        />
      ))}
    </>
  );
}
