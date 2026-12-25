import { useQuery } from "@tanstack/react-query";
import type { SessionSummary } from "@/lib/types";
import { queries } from "@/lib/queries";
import { useOpenChat } from "@/lib/navigation";
import { activityOf, isActive } from "@/lib/activity";
import { formatShortRelative } from "@/lib/format";
import { usePrefetchChat } from "@/lib/prefetch";
import { SourceIcon } from "./SourceIcon";
import { RunStatus } from "./RunStatus";

/**
 * One chat in a page list (overview, projects): status, logo, title, where it
 * ran and when. Click opens it, Ctrl/middle-click opens a browser tab.
 */
export function ChatRow({
  session,
  showProject = true,
}: {
  session: SessionSummary;
  showProject?: boolean;
}) {
  const openChat = useOpenChat();
  const prefetch = usePrefetchChat(session.id, session.message_count);
  const { data: delta } = useQuery(queries.delta());
  const link = delta?.sessions[session.id];
  const project = link ? delta?.projects[link.project]?.name : session.project?.name;
  const { state, label } = activityOf(session);
  const meta = [
    showProject && project,
    session.device ?? null,
    isActive(state) ? label : null,
    `${session.user_message_count} prompt${session.user_message_count === 1 ? "" : "s"}`,
  ].filter(Boolean);
  return (
    <button
      type="button"
      onClick={(event) => openChat(session, { event })}
      onAuxClick={(event) => {
        if (event.button === 1) openChat(session, { event });
      }}
      {...prefetch}
      className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-accent"
    >
      <SourceIcon source={session.source} className="h-4 w-4 shrink-0" />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[0.8125rem]">{session.title || session.id}</span>
        <span className="block truncate text-xs text-muted-foreground">{meta.join(" · ")}</span>
      </span>
      <RunStatus session={session} compact />
      <span className="w-10 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
        {formatShortRelative(session.updated_at)}
      </span>
    </button>
  );
}
