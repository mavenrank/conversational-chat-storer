import { useQuery } from "@tanstack/react-query";
import { FolderGit2 } from "lucide-react";
import { queries } from "@/lib/queries";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

/**
 * The Delta project a chat's folder belongs to, with its branch and whether it
 * has unpushed or uncommitted work. Hidden when Delta has never been reached.
 */
export function ProjectBadge({ sessionId, fallback }: { sessionId: string; fallback?: string }) {
  const { data } = useQuery(queries.delta());
  const link = data?.sessions[sessionId];
  const project = link && data?.projects[link.project];
  if (!link || !project)
    return fallback ? <span className="truncate">{fallback}</span> : null;

  const pending = [
    link.dirty > 0 && `${link.dirty} uncommitted`,
    link.ahead > 0 && `${link.ahead} unpushed`,
    link.behind > 0 && `${link.behind} behind`,
  ].filter(Boolean) as string[];

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <a
          href={project.url ?? undefined}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-w-0 items-center gap-1 hover:text-foreground"
        >
          <FolderGit2 size={12} className="shrink-0" />
          <span className="truncate">{project.name}</span>
          {link.branch && <span className="truncate">· {link.branch}</span>}
          {pending.length > 0 && (
            <span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden />
          )}
        </a>
      </TooltipTrigger>
      <TooltipContent>
        <div>
          Project in Delta{project.status ? ` (${project.status})` : ""}
        </div>
        {pending.length > 0 && <div>{pending.join(", ")}</div>}
        {!link.git && <div>Plain folder, not a git checkout</div>}
        {data?.origin !== "api" && (
          <div className="text-muted-foreground">
            Delta isn't open; last known state shown
          </div>
        )}
      </TooltipContent>
    </Tooltip>
  );
}
