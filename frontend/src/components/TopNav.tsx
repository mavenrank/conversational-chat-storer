import { Moon, Search, Settings, Sun } from "lucide-react";
import { Link, useRouterState } from "@tanstack/react-router";
import { useLiveStatus } from "@/lib/live";
import { cn } from "@/lib/utils";
import { RunSpinner } from "./RunSpinner";
import { Button } from "./ui/button";
import { SidebarTrigger } from "./ui/sidebar";

const ICON_LINK =
  "inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

const PAGES = [
  { to: "/", label: "Chats" },
  { to: "/projects", label: "Projects" },
  { to: "/agents", label: "Agents" },
  { to: "/machines", label: "Machines" },
  { to: "/stats", label: "Statistics" },
] as const;

type NavProps = {
  theme: "dark" | "light";
  onThemeToggle: () => void;
};

export function TopNav(props: NavProps) {
  // Chats is "/" and every chat page; the others match their own paths.
  const path = useRouterState({ select: (state) => state.location.pathname });
  const current = (to: string) =>
    to === "/" ? path === "/" || path.startsWith("/chat/") : path.startsWith(to);
  return (
    <header className="flex h-10 min-w-0 shrink-0 items-center gap-1.5 border-b border-border bg-background px-1.5 sm:px-2">
      <SidebarTrigger />
      <span className="grid h-5 w-5 shrink-0 place-items-center rounded bg-primary text-[0.625rem] font-bold text-primary-foreground">
        C
      </span>
      <nav className="ml-1 flex min-w-0 items-center gap-0.5 overflow-x-auto" aria-label="Pages">
        {PAGES.map((page) => (
          <Link
            key={page.to}
            to={page.to}
            className={cn(
              "whitespace-nowrap rounded-md px-2 py-1 text-[0.8125rem] text-muted-foreground hover:bg-accent hover:text-foreground",
              current(page.to) && "bg-accent text-foreground",
            )}
          >
            {page.label}
          </Link>
        ))}
      </nav>
      <div className="ml-auto flex shrink-0 items-center gap-1">
        <LiveStatus />
        <Link
          to="/search"
          title="Search every chat (Ctrl+K to jump to one)"
          className="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
        >
          <Search size={14} />
          <kbd className="hidden font-sans text-[0.6875rem] lg:inline">Ctrl K</kbd>
        </Link>
        <Button
          variant="ghost"
          size="icon"
          onClick={props.onThemeToggle}
          aria-label="Toggle theme"
          title="Toggle theme"
          className="h-7 w-7"
        >
          {props.theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </Button>
        <Link
          to="/settings/$section"
          params={{ section: "general" }}
          aria-label="Settings"
          title="Settings"
          className={ICON_LINK}
          activeOptions={{ includeSearch: false }}
          activeProps={{ className: "bg-accent text-foreground" }}
        >
          <Settings size={15} />
        </Link>
      </div>
    </header>
  );
}

/** Quiet unless something is off: still indexing, or the live stream is down. */
function LiveStatus() {
  const { connected, indexing } = useLiveStatus();
  if (connected && !indexing) return null;
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      title={
        connected
          ? "Reading chat history in the background. The list fills in as it goes."
          : "Lost the live connection to the CCS server. Retrying."
      }
    >
      <RunSpinner size={12} active />
      {connected ? "Indexing" : "Reconnecting"}
    </span>
  );
}
