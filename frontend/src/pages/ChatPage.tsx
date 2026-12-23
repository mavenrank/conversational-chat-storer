import { Activity, useCallback, useEffect } from "react";
import { useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { chatRoute } from "@/router";
import { KEEP_MOUNTED, useRecent } from "@/lib/recent";
import { usePrefs } from "@/lib/prefs";
import { queries } from "@/lib/queries";
import type { ChatSearch } from "@/lib/navigation";
import { SplitPane } from "@/components/SplitPane";
import { Transcript } from "@/components/TranscriptView";

/**
 * The open chat, plus the last few chats viewed kept mounted but hidden, so
 * going back to one keeps its scroll position and opened steps without
 * refetching. Older ones are unmounted; their data stays in the query cache.
 */
export function ChatPage() {
  const { chatId } = chatRoute.useParams();
  const search = chatRoute.useSearch();
  const shown = useRecent((s) => s.shown);
  const recent = useRecent((s) => s.recent);

  useEffect(() => {
    shown(chatId, search.split ? { split: search.split } : undefined);
  }, [chatId, search.split, shown]);

  const mounted = [chatId, ...recent.map((r) => r.id).filter((id) => id !== chatId)].slice(
    0,
    KEEP_MOUNTED,
  );

  return (
    <>
      {mounted.map((id) => {
        const active = id === chatId;
        const split = active
          ? search.split
          : (recent.find((r) => r.id === id)?.search as ChatSearch | undefined)?.split;
        return (
          <Activity key={id} mode={active ? "visible" : "hidden"}>
            <ChatPane id={id} split={split} turn={active ? search.turn : undefined} active={active} />
          </Activity>
        );
      })}
    </>
  );
}

function ChatPane({
  id,
  split,
  turn,
  active,
}: {
  id: string;
  split?: string;
  turn?: number;
  active: boolean;
}) {
  const navigate = useNavigate();
  const showApprovalReviews = usePrefs((p) => p.showApprovalReviews);
  const forget = useRecent((s) => s.forget);
  const { data: childOutline } = useQuery({ ...queries.outline(split ?? ""), enabled: !!split });
  const child = childOutline?.session;

  const setSplit = useCallback(
    (next: string | undefined) => {
      if (!active) return;
      void navigate({
        to: "/chat/$chatId",
        params: { chatId: id },
        search: { split: next },
        replace: true,
      });
    },
    [active, id, navigate],
  );
  const openSubagent = useCallback((childId: string) => setSplit(childId), [setSplit]);

  // A hidden approval review stays closed while reviews are hidden.
  const hideChild = !!child?.is_approval_review && !showApprovalReviews;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SplitPane
        left={
          <Transcript
            sessionId={id}
            turn={turn}
            onOpenSubagent={openSubagent}
            showApprovalReviews={showApprovalReviews}
            onClose={() => {
              forget(id);
              void navigate({ to: "/" });
            }}
          />
        }
        right={
          split && !hideChild ? (
            <Transcript
              sessionId={split}
              onOpenSubagent={openSubagent}
              showApprovalReviews={showApprovalReviews}
              compact
              onClose={() => setSplit(undefined)}
            />
          ) : null
        }
        rightTitle={child?.title}
        rightIsApprovalReview={child?.is_approval_review}
        onCloseRight={() => setSplit(undefined)}
      />
    </div>
  );
}
