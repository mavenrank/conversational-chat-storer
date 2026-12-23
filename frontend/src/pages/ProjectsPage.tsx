import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Folder, FolderGit2, Search } from "lucide-react";
import { queries } from "@/lib/queries";
import { isNotFound } from "@/lib/api";
import type { ProjectRow, StatsBy, StatsMetric } from "@/lib/types";
import { formatShortRelative } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ChatRow } from "@/components/ChatRow";
import { Empty, Page, Panel } from "@/components/Page";
import { Segmented, StatTile } from "@/components/charts/Charts";
import { formatMetric } from "@/components/charts/scale";
import { METRICS, RANGES, SeriesChart } from "./StatsPage";

type SortKey = "last_at" | "name" | "chats" | "prompts_7d" | "output_tokens_30d" | "cost_30d";

const COLUMNS: { key: SortKey; label: string; numeric?: boolean; title?: string }[] = [
  { key: "name", label: "Project" },
  { key: "chats", label: "Chats", numeric: true },
  { key: "prompts_7d", label: "Prompts 7d", numeric: true },
  { key: "output_tokens_30d", label: "Output 30d", numeric: true, title: "Output tokens, agent runs included" },
  { key: "cost_30d", label: "Value 30d", numeric: true, title: "At API rates; not money spent" },
  { key: "last_at", label: "Last active", numeric: true },
];

/** `/projects`: Delta's projects (or plain folders) with their chats. */
export function ProjectsPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery(queries.projects());
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "last_at", desc: true });
  const [folders, setFolders] = useState(false);

  const rows = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const list = (data?.projects ?? []).filter(
      (p) => (folders || p.delta || !data?.delta) && (!needle || p.name.toLowerCase().includes(needle)),
    );
    const value = (p: ProjectRow) => (sort.key === "name" ? p.name.toLowerCase() : (p[sort.key] ?? ""));
    return [...list].sort((a, b) => {
      const x = value(a);
      const y = value(b);
      const order = x < y ? -1 : x > y ? 1 : 0;
      return sort.desc ? -order : order;
    });
  }, [data, filter, sort, folders]);
  const hiddenFolders = data?.delta ? data.projects.filter((p) => !p.delta).length : 0;

  return (
    <Page
      wide
      title="Projects"
      subtitle={
        data?.delta
          ? "Projects from Delta, matched by each chat's folder on each machine."
          : "Delta isn't reachable, so chats are grouped by folder name."
      }
      actions={
        <label className="flex h-8 items-center gap-2 rounded-md border border-border px-2 text-[0.8125rem]">
          <Search size={14} className="text-muted-foreground" />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter projects"
            className="w-40 bg-transparent outline-none placeholder:text-muted-foreground"
          />
        </label>
      }
    >
      <div className="overflow-x-auto rounded-[0.625rem] border border-border bg-card">
        <table className="w-full text-[0.8125rem]">
          <thead className="text-xs text-muted-foreground">
            <tr>
              {COLUMNS.map((c) => (
                <th key={c.key} className={cn("px-3 py-2 font-medium", c.numeric ? "text-right" : "text-left")} title={c.title}>
                  <button
                    type="button"
                    onClick={() =>
                      setSort((s) => ({ key: c.key, desc: s.key === c.key ? !s.desc : c.key !== "name" }))
                    }
                    className={cn("hover:text-foreground", sort.key === c.key && "text-foreground")}
                  >
                    {c.label}
                    {sort.key === c.key ? (sort.desc ? " ↓" : " ↑") : ""}
                  </button>
                </th>
              ))}
              <th className="px-3 py-2 text-left font-medium">Machines</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <tr
                key={p.id}
                onClick={() => void navigate({ to: "/projects/$projectId", params: { projectId: p.id } })}
                className="cursor-pointer border-t border-border hover:bg-accent"
              >
                <td className="max-w-80 px-3 py-2">
                  <div className="flex items-center gap-2">
                    {p.delta ? (
                      <FolderGit2 size={14} className="shrink-0 text-muted-foreground" />
                    ) : (
                      <Folder size={14} className="shrink-0 text-muted-foreground" />
                    )}
                    <Link
                      to="/projects/$projectId"
                      params={{ projectId: p.id }}
                      onClick={(e) => e.stopPropagation()}
                      className="truncate font-medium"
                    >
                      {p.name}
                    </Link>
                    <ProjectState project={p} />
                  </div>
                  {p.branch && (
                    <p className="ml-6 truncate text-xs text-muted-foreground">
                      {p.branch}
                      {p.dirty > 0 && ` · ${p.dirty} uncommitted`}
                      {p.ahead > 0 && ` · ${p.ahead} unpushed`}
                    </p>
                  )}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{p.chats}</td>
                <td className="px-3 py-2 text-right tabular-nums">{p.prompts_7d || "–"}</td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {p.output_tokens_30d ? formatMetric("output", p.output_tokens_30d) : "–"}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{p.cost_30d ? formatMetric("cost", p.cost_30d) : "–"}</td>
                <td className="px-3 py-2 text-right tabular-nums text-muted-foreground">{formatShortRelative(p.last_at)}</td>
                <td className="px-3 py-2 text-xs text-muted-foreground">{p.machines.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <Empty>{isLoading ? "Loading projects…" : "No projects match."}</Empty>}
      </div>
      {hiddenFolders > 0 && (
        <button
          type="button"
          onClick={() => setFolders((v) => !v)}
          className="mt-3 text-xs text-muted-foreground hover:text-foreground"
        >
          {folders ? "Hide" : "Show"} {hiddenFolders} folders Delta doesn't track
        </button>
      )}
    </Page>
  );
}

function ProjectState({ project }: { project: ProjectRow }) {
  if (project.running)
    return (
      <span className="inline-flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
        <span className="ccs-working-dot h-1.5 w-1.5 rounded-full bg-add" aria-hidden />
        {project.running} working
      </span>
    );
  if (project.waiting) return <span className="shrink-0 text-xs text-muted-foreground">{project.waiting} waiting</span>;
  return null;
}

/** `/projects/$projectId`: one project's numbers over time and its chats. */
export function ProjectPage() {
  const { projectId } = useParams({ from: "/projects/$projectId" });
  const { data, error } = useQuery(queries.project(projectId));
  const [days, setDays] = useState(90);
  const [metric, setMetric] = useState<StatsMetric>("prompts");
  const [by, setBy] = useState<StatsBy>("source");

  if (error)
    return (
      <Page title="Project">
        <Empty>{isNotFound(error) ? "No chats belong to this project." : "Could not load this project."}</Empty>
      </Page>
    );
  const p = data?.project;
  return (
    <Page
      wide
      title={p?.name ?? "Project"}
      subtitle={
        p && (
          <>
            {p.delta ? "Delta project" : "Folder"}
            {p.branch && ` · ${p.branch}`}
            {p.machines.length > 0 && ` · ${p.machines.join(", ")}`}
          </>
        )
      }
      actions={
        p?.url && (
          <a
            href={p.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-8 items-center gap-1 rounded-md border border-border px-2.5 text-xs hover:bg-accent"
          >
            Open in Delta <ArrowUpRight size={13} />
          </a>
        )
      }
    >
      {p && (
        <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Chats" value={p.chats.toLocaleString()} hint={`${p.automated} started by automation`} />
          <StatTile label="Prompts" value={p.prompts.toLocaleString()} hint={`${p.prompts_7d} in the last 7 days`} />
          <StatTile label="Output tokens, 30 days" value={formatMetric("output", p.output_tokens_30d)} />
          <StatTile label="API value, 30 days" value={formatMetric("cost", p.cost_30d)} hint="At API rates; not money spent" />
        </div>
      )}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Segmented label="Measure" value={metric} options={METRICS} onChange={setMetric} />
        <span className="text-xs text-muted-foreground">by</span>
        <Segmented
          label="Split by"
          value={by}
          options={[
            { value: "source", label: "Tool" },
            { value: "model", label: "Model" },
            { value: "device", label: "Machine" },
          ]}
          onChange={setBy}
        />
        <span className="flex-1" />
        <Segmented label="Range" value={days} options={RANGES} onChange={setDays} />
      </div>
      <SeriesChart days={days} by={by} metric={metric} project={projectId} />
      <Panel title={data ? `Chats · ${data.chats.length}` : "Chats"} className="mt-4">
        {data?.chats.length ? (
          <div className="grid gap-x-3 md:grid-cols-2">
            {data.chats.map((s) => (
              <ChatRow key={s.id} session={s} showProject={false} />
            ))}
          </div>
        ) : (
          <Empty>{data ? "No chats." : "Loading…"}</Empty>
        )}
      </Panel>
    </Page>
  );
}
