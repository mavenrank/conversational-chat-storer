import { Activity, useCallback, useEffect } from "react";
import { useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { chatRoute } from "@/router";
import { KEEP_MOUNTED, useTabs } from "@/lib/tabs";
import { usePrefs } from "@/lib/prefs";
import { queries } from "@/lib/queries";
import type { ChatSearch } from "@/lib/navigation";
import { SplitPane } from "@/components/SplitPane";
import { Transcript } from "@/components/TranscriptView";

/**
 * The open chat, plus the last few chats kept mounted but hidden, so switching
 * tabs back keeps scroll position and opened steps without refetching.
 */
export function ChatPage() {
  const { chatId } = chatRoute.useParams();
  const search = chatRoute.useSearch();
  const shown = useTabs((s) => s.shown);
  const tabs = useTabs((s) => s.tabs);
  const recent = useTabs((s) => s.recent);

  useEffect(() => {
    shown(chatId, search.split ? { split: search.split } : undefined);
  }, [chatId, search.split, shown]);

  const open = new Set(tabs.map((t) => t.id));
  const mounted = [
    chatId,
    ...recent.filter((id) => id !== chatId && open.has(id)),
  ].slice(0, KEEP_MOUNTED);

  return (
    <>
      {mounted.map((id) => {
        const active = id === chatId;
        const split = active
          ? search.split
          : (tabs.find((t) => t.id === id)?.search as ChatSearch | undefined)?.split;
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
  const close = useTabs((s) => s.close);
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
              const next = close(id);
              void navigate(
                next
                  ? { to: "/chat/$chatId", params: { chatId: next } }
                  : { to: "/" },
              );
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
