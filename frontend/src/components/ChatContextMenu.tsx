import { useState, type ComponentType, type ReactNode } from "react";
import { useNavigate } from "@tanstack/react-router";
import { Download, ExternalLink, GanttChart, Link2 } from "lucide-react";
import type { SessionSummary } from "@/lib/types";
import { chatPath } from "@/lib/recent";
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from "./ui/context-menu";
import { ChatDetails } from "./ChatDetails";

/**
 * One right-click menu for a whole list of chats: rows carry `data-chat-id`,
 * and the menu shows the details and actions for the row clicked. One menu
 * instead of one per row keeps a list of thousands light.
 */
export function ChatContextMenu({
  find,
  children,
}: {
  find: (id: string) => SessionSummary | undefined;
  children: ReactNode;
}) {
  const [session, setSession] = useState<SessionSummary | null>(null);
  return (
    <ContextMenu>
      <ContextMenuTrigger
        asChild
        onContextMenu={(event) => {
          const row = (event.target as HTMLElement).closest<HTMLElement>("[data-chat-id]");
          const found = row ? find(row.dataset.chatId!) : undefined;
          if (!found) {
            event.preventDefault();
            return;
          }
          setSession(found);
        }}
      >
        {children}
      </ContextMenuTrigger>
      <ContextMenuContent>{session && <ChatMenuBody session={session} />}</ContextMenuContent>
    </ContextMenu>
  );
}

type MenuItem = ComponentType<{ onSelect?: (event: Event) => void; children?: ReactNode }>;

/** Title, details and actions; the same body in right-click and dropdown menus. */
export function ChatMenuBody({
  session,
  Item = ContextMenuItem,
  Separator = ContextMenuSeparator,
}: {
  session: SessionSummary;
  Item?: MenuItem;
  Separator?: ComponentType<{ className?: string }>;
}) {
  const navigate = useNavigate();
  const family = session.subagent_count > 0 || session.is_subagent || session.started_by_agent;
  return (
    <>
      <p className="truncate px-2 pb-0.5 pt-1.5 text-[0.8125rem] font-medium" title={session.title}>
        {session.title || "Untitled chat"}
      </p>
      <ChatDetails session={session} />
      <Separator />
      <Item onSelect={() => window.open(chatPath(session.id), "_blank", "noopener")}>
        <ExternalLink size={13} /> Open in a new browser tab
      </Item>
      <Item
        onSelect={() =>
          void navigator.clipboard?.writeText(`${location.origin}${chatPath(session.id)}`)
        }
      >
        <Link2 size={13} /> Copy link
      </Item>
      {family && (
        <Item onSelect={() => void navigate({ to: "/agents/$chatId", params: { chatId: session.id } })}>
          <GanttChart size={13} /> Agent timeline
        </Item>
      )}
      <Item
        onSelect={() => {
          const link = document.createElement("a");
          link.href = `/api/sessions/${encodeURI(session.id)}/markdown`;
          link.download = `${session.id.replace(/[:/\\@]/g, "_")}.md`;
          link.click();
        }}
      >
        <Download size={13} /> Download as Markdown
      </Item>
    </>
  );
}
