import { useEffect, useMemo, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useNavigate } from "@tanstack/react-router";
import { ArrowRight, Search } from "lucide-react";
import type { SessionSummary, SourceId } from "@/lib/types";
import { rankTitles } from "@/lib/palette";
import { useOpenChat } from "@/lib/navigation";
import { useTabs } from "@/lib/tabs";
import { formatShortRelative } from "@/lib/format";
import { cn } from "@/lib/utils";
import { SourceIcon } from "./SourceIcon";

const PAGES = [
  { to: "/", label: "Overview" },
  { to: "/projects", label: "Projects" },
  { to: "/agents", label: "Agents" },
  { to: "/machines", label: "Machines" },
  { to: "/stats", label: "Statistics" },
  { to: "/search", label: "Search" },
  { to: "/spend", label: "Spending" },
  { to: "/settings", label: "Settings" },
] as const;

type Item =
  | { kind: "chat"; session: SessionSummary }
  | { kind: "page"; to: (typeof PAGES)[number]["to"]; label: string }
  | { kind: "search"; query: string };

/**
 * Ctrl+K: jump to a chat by title, go to a page, or search every chat.
 * Titles come from the history list already in memory, so it answers at once.
 */
export function CommandPalette({ sessions }: { sessions: readonly SessionSummary[] }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const navigate = useNavigate();
  const openChat = useOpenChat();
  const tabs = useTabs((s) => s.tabs);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => !value);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const needle = query.trim();
    if (!needle) {
      // Open tabs first, then the pages.
      const byId = new Map(sessions.map((s) => [s.id, s]));
      const recent = tabs
        .map((t) => byId.get(t.id))
        .filter((s): s is SessionSummary => !!s)
        .slice(0, 6)
        .map((session) => ({ kind: "chat" as const, session }));
      return [...recent, ...PAGES.map((p) => ({ kind: "page" as const, ...p }))];
    }
    const lower = needle.toLowerCase();
    return [
      ...rankTitles(sessions, needle, 8).map((session) => ({ kind: "chat" as const, session })),
      ...PAGES.filter((p) => p.label.toLowerCase().startsWith(lower)).map((p) => ({
        kind: "page" as const,
        ...p,
      })),
      { kind: "search" as const, query: needle },
    ];
  }, [query, sessions, tabs]);
  useEffect(() => setActive(0), [items]);

  const choose = (item: Item | undefined, event?: { ctrlKey?: boolean; metaKey?: boolean }) => {
    if (!item) return;
    setOpen(false);
    if (item.kind === "chat") openChat(item.session, { event });
    else if (item.kind === "page") void navigate({ to: item.to });
    else void navigate({ to: "/search", search: { q: item.query } });
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-[12vh] z-50 w-[calc(100vw-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-background shadow-2xl outline-none"
        >
          <Dialog.Title className="sr-only">Go to a chat or page</Dialog.Title>
          <div className="flex items-center gap-2 border-b border-border px-3">
            <Search size={16} className="shrink-0 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  const step = e.key === "ArrowDown" ? 1 : -1;
                  setActive((i) => (i + step + items.length) % items.length);
                } else if (e.key === "Enter") {
                  e.preventDefault();
                  choose(items[active], e);
                }
              }}
              placeholder="Chat title, page, or search all chats"
              aria-label="Go to a chat or page"
              role="combobox"
              aria-expanded
              aria-controls="ccs-palette-list"
              aria-activedescendant={items[active] ? `ccs-palette-${active}` : undefined}
              className="h-11 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            />
            <kbd className="rounded border border-border px-1.5 text-[0.6875rem] text-muted-foreground">Esc</kbd>
          </div>
          <ul id="ccs-palette-list" role="listbox" className="max-h-[50vh] overflow-y-auto p-1.5">
            {items.map((item, i) => (
              <li
                key={item.kind === "chat" ? item.session.id : item.kind === "page" ? item.to : "search"}
                id={`ccs-palette-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseMove={() => setActive(i)}
                onClick={(e) => choose(item, e)}
                className={cn(
                  "flex cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[0.8125rem]",
                  i === active && "bg-accent",
                )}
              >
                {item.kind === "chat" ? (
                  <>
                    <SourceIcon source={item.session.source as SourceId} className="h-4 w-4 shrink-0" />
                    <span className="min-w-0 flex-1 truncate">{item.session.title || item.session.id}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {[item.session.device, formatShortRelative(item.session.updated_at)]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </>
                ) : item.kind === "page" ? (
                  <>
                    <ArrowRight size={15} className="shrink-0 text-muted-foreground" />
                    <span className="flex-1">{item.label}</span>
                    <span className="text-xs text-muted-foreground">Page</span>
                  </>
                ) : (
                  <>
                    <Search size={15} className="shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate">
                      Search every chat for “{item.query}”
                    </span>
                  </>
                )}
              </li>
            ))}
          </ul>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
