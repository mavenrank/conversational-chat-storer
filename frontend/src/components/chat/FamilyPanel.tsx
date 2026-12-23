import { useMemo, useState } from "react";
import { ChevronRight, Columns2, GitBranch, GitFork, ShieldCheck } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { queries } from "@/lib/queries";
import { useOpenChat } from "@/lib/navigation";
import type { FamilyNode, SourceId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { SourceIcon } from "../SourceIcon";

const SOURCES = new Set(["claude", "codex", "gemini", "opencode", "kilocode"]);

/**
 * Where this chat sits among the agents that worked with it: a breadcrumb
 * from the chat that started it all, and the whole tree below that root.
 */
export function FamilyPanel({
  sessionId,
  onOpenBeside,
}: {
  sessionId: string;
  onOpenBeside?: (id: string, title: string) => void;
}) {
  const { data } = useQuery(queries.family(sessionId));
  const [open, setOpen] = useState(false);
  const openChat = useOpenChat();

  const { path, depth } = useMemo(() => {
    const byId = new Map<string, FamilyNode>();
    const children = new Map<string, FamilyNode[]>();
    for (const node of data?.nodes ?? []) {
      byId.set(node.id, node);
      if (node.parent) children.set(node.parent, [...(children.get(node.parent) ?? []), node]);
    }
    const path: FamilyNode[] = [];
    let at = byId.get(sessionId);
    while (at?.parent && path.length < 20) {
      at = byId.get(at.parent);
      if (at) path.unshift(at);
    }
    const depth = new Map<string, number>();
    const walk = (id: string, d: number) => {
      depth.set(id, d);
      for (const child of children.get(id) ?? []) walk(child.id, d + 1);
    };
    if (data) walk(data.root, 0);
    return { path, depth };
  }, [data, sessionId]);

  if (!data || data.nodes.length < 2) return null;
  const others = data.nodes.length - 1;
  const running = data.nodes.filter((n) => n.status === "running").length;
  const ordered = data.nodes.filter((n) => depth.has(n.id));

  const open_ = (node: FamilyNode, event?: React.MouseEvent) => {
    if (!node.listed) return;
    if (event?.shiftKey && onOpenBeside) onOpenBeside(node.id, node.title);
    else openChat({ id: node.id, title: node.title, source: node.source as SourceId }, { event });
  };

  return (
    <div className="mt-1.5 text-xs text-muted-foreground">
      {path.length > 0 && (
        <nav aria-label="Started from" className="mb-1 flex min-w-0 flex-wrap items-center gap-1">
          {path.map((node) => (
            <span key={node.id} className="inline-flex min-w-0 items-center gap-1">
              <button
                type="button"
                onClick={(e) => open_(node, e)}
                disabled={!node.listed}
                className="max-w-[16rem] truncate rounded px-1 py-0.5 hover:bg-accent hover:text-foreground disabled:hover:bg-transparent"
                title={node.title}
              >
                {node.title || "Untitled"}
              </button>
              <ChevronRight size={11} className="shrink-0" />
            </span>
          ))}
        </nav>
      )}
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded py-1 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronRight size={12} className={cn("transition-transform", open && "rotate-90")} />
        <GitBranch size={12} />
        {others} {others === 1 ? "agent" : "agents"} in this family
        {running > 0 && <span className="text-foreground">· {running} running</span>}
      </button>
      <Link
        to="/agents/$chatId"
        params={{ chatId: data.root }}
        className="ml-2 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
      >
        Timeline
      </Link>
      {open && (
        <ul className="mt-1 max-h-[22rem] overflow-y-auto rounded-md border border-border/70 bg-card/40 py-1">
          {ordered.map((node) => (
            <li key={node.id}>
              <div
                className={cn(
                  "group/node flex items-center gap-1.5 py-1 pr-2",
                  node.id === sessionId && "bg-accent/60 text-foreground",
                )}
                style={{ paddingLeft: `${0.5 + (depth.get(node.id) ?? 0) * 1}rem` }}
              >
                <button
                  type="button"
                  onClick={(e) => open_(node, e)}
                  onAuxClick={(e) => open_(node, e)}
                  disabled={!node.listed}
                  title={node.listed ? "Open (Shift: beside, Ctrl: new browser tab)" : "Not in this machine's history"}
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left hover:text-foreground disabled:cursor-default disabled:opacity-60"
                >
                  {SOURCES.has(node.source) ? (
                    <SourceIcon source={node.source as SourceId} className="h-3 w-3 shrink-0" />
                  ) : (
                    <span className="h-3 w-3 shrink-0" />
                  )}
                  {node.kind === "fork" && <GitFork size={11} className="shrink-0" />}
                  {node.kind === "review" && <ShieldCheck size={11} className="shrink-0" />}
                  <span className="truncate">{node.title || "Untitled"}</span>
                </button>
                <span className="shrink-0 tabular-nums">
                  {[node.kind === "delegate" ? "delegated" : "", node.model].filter(Boolean).join(" · ")}
                </span>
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
        </ul>
      )}
    </div>
  );
}
