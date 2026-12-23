import { useEffect, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import type { SessionSummary } from "./lib/types";
import { Outlet, useNavigate, useParams } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { useLiveIndex } from "@/lib/live";
import { useTabs } from "@/lib/tabs";
import { usePrefs } from "@/lib/prefs";
import { useOpenChat } from "@/lib/navigation";
import { useStableSessionOrder } from "@/hooks/useStableSessionOrder";
import { TopNav } from "@/components/TopNav";
import { TabBar } from "@/components/TabBar";
import { SessionList } from "@/components/SessionList";
import { TooltipProvider } from "@/components/ui/tooltip";
import {
  Sidebar,
  SidebarInset,
  SidebarProvider,
  useSidebar,
} from "@/components/ui/sidebar";
import { ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

const EMPTY: SessionSummary[] = [];

/** The layout every page shares: top bar, history sidebar, tabs, the page. */
export function Shell() {
  return (
    <TooltipProvider delayDuration={300}>
      <SidebarProvider>
        <ShellContent />
      </SidebarProvider>
    </TooltipProvider>
  );
}

function ShellContent() {
  const { isMobile, setOpenMobile } = useSidebar();
  const navigate = useNavigate();
  const openChat = useOpenChat();
  const { chatId: activeId = null } = useParams({ strict: false }) as {
    chatId?: string;
  };
  const [sources, setSources] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const { theme, includeSubagents, showApprovalReviews, set: setPrefs } =
    usePrefs();
  const tabs = useTabs((s) => s.tabs);
  const { close, pin, retitle } = useTabs.getState();

  useEffect(() => {
    const root = document.documentElement;
    const update = () => {
      root.dataset.ccsPaused = String(document.hidden);
    };
    update();
    document.addEventListener("visibilitychange", update);
    return () => {
      document.removeEventListener("visibilitychange", update);
      delete root.dataset.ccsPaused;
    };
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  useLiveIndex();
  const { data: sessions, isLoading } = useQuery(
    queries.sessions({
      sources: sources.length ? sources : undefined,
      includeSubagents,
      includeApprovalReviews: showApprovalReviews,
    }),
  );

  const history = useStableSessionOrder(
    sessions,
    JSON.stringify([
      sources.slice().sort(),
      includeSubagents,
      showApprovalReviews,
    ]),
  );

  // Tabs opened from a link start with the id as their title.
  useEffect(() => {
    if (sessions?.length)
      retitle(new Map(sessions.map((s) => [s.id, s.title || s.id])));
  }, [sessions, retitle]);

  const goTo = (id: string | null) =>
    void navigate(
      id
        ? {
            to: "/chat/$chatId",
            params: { chatId: id },
            search: (useTabs.getState().tabs.find((t) => t.id === id)?.search ??
              {}) as { split?: string },
          }
        : { to: "/" },
    );
  const closeTab = (id: string) => {
    const next = close(id);
    if (id === activeId) goTo(next);
  };

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const ids = useTabs.getState().tabs.map((t) => t.id);
      if (event.ctrlKey && event.key === "Tab" && ids.length) {
        event.preventDefault();
        const index = activeId ? ids.indexOf(activeId) : -1;
        const step = event.shiftKey ? -1 : 1;
        goTo(ids[(index + step + ids.length) % ids.length]);
      }
      if (event.ctrlKey && event.key.toLowerCase() === "w" && activeId) {
        event.preventDefault();
        closeTab(activeId);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <>
      <TopNav
        theme={theme}
        onThemeToggle={() =>
          setPrefs({ theme: theme === "dark" ? "light" : "dark" })
        }
        includeSubagents={includeSubagents}
        onIncludeSubagentsChange={(value) =>
          setPrefs({ includeSubagents: value })
        }
        showApprovalReviews={showApprovalReviews}
        onShowApprovalReviewsChange={(value) =>
          setPrefs({ showApprovalReviews: value })
        }
      />

      <CommandPalette sessions={sessions ?? EMPTY} />

      <ResizablePanelGroup
        key={isMobile ? "mobile-history" : "desktop-history"}
        orientation="horizontal"
        className="min-h-0 flex-1"
        id="history-layout"
      >
        <Sidebar>
          <SessionList
            sources={sources}
            onSourcesChange={setSources}
            filter={filter}
            onFilterChange={setFilter}
            sessions={history.sessions}
            canSortByLatest={history.canSortByLatest}
            onSortByLatest={history.sortByLatest}
            activeId={activeId}
            openIds={tabs.map((t) => t.id)}
            loading={isLoading}
            includeSubagents={includeSubagents}
            onIncludeSubagentsChange={(value) =>
              setPrefs({ includeSubagents: value })
            }
            onOpen={(session, event) => {
              openChat(session, { event });
              if (isMobile && !event?.ctrlKey && !event?.metaKey)
                setOpenMobile(false);
            }}
            onPin={(session) => openChat(session, { pin: true })}
          />
        </Sidebar>

        <ResizablePanel id="reader" minSize={isMobile ? 0 : "21.25rem"}>
          <SidebarInset>
            <TabBar
              tabs={tabs}
              activeId={activeId}
              onActivate={goTo}
              onClose={closeTab}
              onPin={pin}
            />
            <div className="relative min-h-0 flex-1">
              <Outlet />
            </div>
          </SidebarInset>
        </ResizablePanel>
      </ResizablePanelGroup>
    </>
  );
}
