import { useEffect, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import type { SessionSummary } from "./lib/types";
import { Outlet, useParams } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { useLiveIndex } from "@/lib/live";
import { usePrefs } from "@/lib/prefs";
import { useOpenChat } from "@/lib/navigation";
import { useStableSessionOrder } from "@/hooks/useStableSessionOrder";
import { TopNav } from "@/components/TopNav";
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

/** The layout every page shares: top bar, chat sidebar, the page. */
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
  const openChat = useOpenChat();
  const { chatId: activeId = null } = useParams({ strict: false }) as {
    chatId?: string;
  };
  const [sources, setSources] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const { theme, includeSubagents, showApprovalReviews, set: setPrefs } =
    usePrefs();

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

  return (
    <>
      <TopNav
        theme={theme}
        onThemeToggle={() =>
          setPrefs({ theme: theme === "dark" ? "light" : "dark" })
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
          />
        </Sidebar>

        <ResizablePanel id="reader" minSize={isMobile ? 0 : "21.25rem"}>
          <SidebarInset>
            <div className="relative min-h-0 flex-1">
              <Outlet />
            </div>
          </SidebarInset>
        </ResizablePanel>
      </ResizablePanelGroup>
    </>
  );
}
