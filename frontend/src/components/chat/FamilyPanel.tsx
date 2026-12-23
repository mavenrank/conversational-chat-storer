import { useMemo } from "react";
import { Bot, Columns2, CornerLeftUp, GanttChart, GitFork, ShieldCheck } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { queries } from "@/lib/queries";
import { useOpenChat } from "@/lib/navigation";
import type { FamilyNode, SessionSummary, SourceId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { SourceIcon } from "../SourceIcon";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "../ui/dropdown-menu";

const SOURCES = new Set(["claude", "codex", "gemini", "opencode", "kilocode"]);

/**
 * The agents that worked with this chat, behind one header button: the chat
 * it was started from, and the whole tree below the chat that started it all.
 * Nothing here takes room from the conversation until asked for.
 */
export function FamilyMenu({
  sessionId,
  onOpenBeside,
  reviews = [],
}: {
  sessionId: string;
  onOpenBeside?: (id: string, title: string, isApprovalReview?: boolean) => void;
  /** Codex approval reviews of this chat, when they are shown. */
  reviews?: SessionSummary[];
}) {
  const { data } = useQuery(queries.family(sessionId));
  const openChat = useOpenChat();

  const { parent, depth } = useMemo(() => {
    const byId = new Map<string, FamilyNode>();
    const children = new Map<string, FamilyNode[]>();
    for (const node of data?.nodes ?? []) {
      byId.set(node.id, node);
      if (node.parent) children.set(node.parent, [...(children.get(node.parent) ?? []), node]);
    }
    const self = byId.get(sessionId);
    const depth = new Map<string, number>();
    const walk = (id: string, d: number) => {
      depth.set(id, d);
      for (const child of children.get(id) ?? []) walk(child.id, d + 1);
    };
    if (data) walk(data.root, 0);
    return { parent: self?.parent ? byId.get(self.parent) : undefined, depth };
  }, [data, sessionId]);

  const nodes = data && data.nodes.length > 1 ? data.nodes.filter((n) => depth.has(n.id)) : [];
  if (nodes.length === 0 && reviews.length === 0) return null;
  const others = Math.max(0, nodes.length - 1);
  const running = nodes.filter((n) => n.status === "running").length;
  const open = (node: FamilyNode, event?: React.MouseEvent) => {
    if (!node.listed) return;
    if (event?.shiftKey && onOpenBeside) onOpenBeside(node.id, node.title);
    else openChat({ id: node.id, title: node.title, source: node.source as SourceId }, { event });
  };

  return (
    <>
      {parent?.listed && (
        <button
          type="button"
          onClick={(e) => open(parent, e)}
          title={`Started from “${parent.title || "Untitled"}”`}
          aria-label="Open the chat this one was started from"
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
        >
          <CornerLeftUp size={14} />
        </button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            title={`${others} ${others === 1 ? "agent" : "agents"} in this family${running ? `, ${running} running` : ""}`}
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs tabular-nums text-muted-foreground hover:bg-accent hover:text-foreground data-[state=open]:bg-accent"
          >
            <Bot size={14} />
            {others > 0 && others}
            {running > 0 && <span className="ccs-working-dot" aria-hidden />}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-[min(26rem,90vw)] p-0">
          {nodes.length > 0 && data && (
            <div className="flex items-center justify-between border-b border-border px-2.5 py-1.5 text-xs text-muted-foreground">
              <span>
                {others} {others === 1 ? "agent" : "agents"}
                {running > 0 && ` · ${running} running`}
              </span>
              <Link
                to="/agents/$chatId"
                params={{ chatId: data.root }}
                className="inline-flex items-center gap-1 hover:text-foreground"
              >
                <GanttChart size={12} /> Timeline
              </Link>
            </div>
          )}
          <ul className="max-h-[min(28rem,60vh)] overflow-y-auto py-1 text-xs">
            {nodes.map((node) => (
              <li key={node.id}>
                <div
                  className={cn(
                    "group/node flex items-center gap-1.5 py-1 pr-2 text-muted-foreground",
                    node.id === sessionId && "bg-accent/60 text-foreground",
                  )}
                  style={{ paddingLeft: `${0.625 + (depth.get(node.id) ?? 0) * 0.875}rem` }}
                >
                  <button
                    type="button"
                    onClick={(e) => open(node, e)}
                    disabled={!node.listed}
                    title={
                      node.listed
                        ? "Open (Shift: beside, Ctrl: new browser tab)"
                        : "Not in this machine's history"
                    }
                    className="flex min-w-0 flex-1 items-center gap-1.5 text-left hover:text-foreground disabled:cursor-default disabled:opacity-60"
                  >
                    {SOURCES.has(node.source) ? (
                      <SourceIcon source={node.source as SourceId} className="h-3 w-3 shrink-0" />
                    ) : (
                      <span className="h-3 w-3 shrink-0" />
                    )}
                    {node.kind === "fork" && <GitFork size={11} className="shrink-0" />}
                    {node.kind === "review" && <ShieldCheck size={11} className="shrink-0" />}
                    <span className="truncate text-foreground/90">{node.title || "Untitled"}</span>
                  </button>
                  {node.model && <span className="shrink-0 tabular-nums">{node.model}</span>}
                  {node.status === "running" && <span className="ccs-working-dot" title="Running" />}
                  {(node.status === "failed" || node.status === "error") && (
                    <span className="text-destructive">failed</span>
                  )}
                  {node.listed && onOpenBeside && node.id !== sessionId && (
                    <button
                      type="button"
                      onClick={() => onOpenBeside(node.id, node.title)}
                      aria-label="Open beside"
                      title="Open beside"
                      className="shrink-0 rounded p-0.5 opacity-0 hover:bg-accent hover:text-foreground group-hover/node:opacity-100"
                    >
                      <Columns2 size={12} />
                    </button>
                  )}
                </div>
              </li>
            ))}
            {reviews.length > 0 && onOpenBeside && (
              <>
                <li className="px-2.5 pb-0.5 pt-2 text-[0.6875rem] text-muted-foreground">
                  Approval reviews
                </li>
                {reviews.map((review) => (
                  <li key={review.id}>
                    <button
                      type="button"
                      onClick={() => onOpenBeside(review.id, review.title, true)}
                      className="flex w-full items-center gap-1.5 px-2.5 py-1 text-left text-muted-foreground hover:bg-accent hover:text-foreground"
                    >
                      <ShieldCheck size={11} className="shrink-0" />
                      <span className="truncate">{review.title}</span>
                    </button>
                  </li>
                ))}
              </>
            )}
          </ul>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}
