import { useEffect } from "react";
import { Navigate } from "@tanstack/react-router";
import { MessagesSquare } from "lucide-react";
import { useRecent } from "@/lib/recent";

/**
 * `/`: Chats. Reopens the chat viewed last; with none yet, says where to start.
 */
export function ChatsHome() {
  const last = useRecent((s) => s.recent[0]);
  useEffect(() => {
    document.title = "CCS";
  }, []);
  if (last)
    return (
      <Navigate
        to="/chat/$chatId"
        params={{ chatId: last.id }}
        search={last.search ?? {}}
        replace
      />
    );
  return (
    <div className="flex h-full items-center justify-center p-6 text-center text-muted-foreground">
      <div className="max-w-xs space-y-2">
        <MessagesSquare size={28} className="mx-auto text-muted-foreground/60" />
        <p className="text-sm font-medium text-foreground">Pick a chat from the sidebar</p>
        <p className="text-xs leading-relaxed">
          Ctrl+K jumps to any chat by name. Right-click a chat for its details.
        </p>
      </div>
    </div>
  );
}
