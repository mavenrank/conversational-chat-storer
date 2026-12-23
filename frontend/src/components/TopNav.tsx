import {
  DatabaseBackup,
  MessagesSquare,
  Moon,
  Search,
  Settings,
  Sun,
  Wallet,
} from "lucide-react";
import { Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queries } from "@/lib/queries";
import { useLiveStatus } from "@/lib/live";
import { RunSpinner } from "./RunSpinner";
import { api } from "@/lib/api";
import { formatBytes, formatShortRelative, formatTokens } from "@/lib/format";
import { Button } from "./ui/button";
import { SidebarTrigger } from "./ui/sidebar";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

const ICON_LINK =
  "inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

const PAGES = [
  { to: "/", label: "Overview" },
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
  const { data: stats } = useQuery(queries.stats());
  const { data: costs } = useQuery(queries.costs());
  // Not money spent: what the same tokens would cost on each lab's API.
  const apiValue =
    costs && costs.updated_at != null
      ? costs.recorded_usd + (costs.estimated_usd ?? 0)
      : null;
  const partial = !!costs && (costs.running || costs.unpriced_sessions > 0);
  return (
    <header className="flex h-12 min-w-0 shrink-0 items-center gap-2 border-b border-border bg-background px-2 sm:gap-3 sm:px-3">
      <SidebarTrigger />
      <div className="flex shrink-0 items-center gap-2">
        <span className="grid h-6 w-6 place-items-center rounded-md bg-primary text-xs font-bold text-primary-foreground">
          C
        </span>
        <span className="whitespace-nowrap text-[0.8125rem] font-semibold tracking-tight sm:text-sm">
          CCS
        </span>
      </div>
      <nav className="ml-2 hidden items-center gap-0.5 md:flex" aria-label="Pages">
        {PAGES.map((page) => (
          <Link
            key={page.to}
            to={page.to}
            activeOptions={{ exact: page.to === "/" }}
            className="rounded-md px-2 py-1 text-[0.8125rem] text-muted-foreground hover:bg-accent hover:text-foreground"
            activeProps={{ className: "bg-accent text-foreground" }}
          >
            {page.label}
          </Link>
        ))}
      </nav>
      <div className="ml-auto flex min-w-0 items-center gap-1 sm:gap-2">
        <LiveStatus />
        <Link
          to="/search"
          title="Search every chat (Ctrl+K to jump)"
          className="hidden h-8 items-center gap-2 rounded-md border border-border px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground sm:inline-flex"
        >
          <Search size={14} />
          <span className="hidden lg:inline">Search</span>
          <kbd className="hidden rounded border border-border px-1 text-[0.6875rem] lg:inline">Ctrl K</kbd>
        </Link>
        {stats && (
          <Tooltip>
            <TooltipTrigger asChild>
              <div className="hidden cursor-default items-center gap-3 pr-2 text-xs text-muted-foreground min-[702px]:flex">
                <Stat
                  label="Chats"
                  value={stats.session_count.toLocaleString()}
                />
                <span className="hidden min-[1170px]:inline">
                  <Stat
                    label="Output"
                    value={formatTokens(stats.output_tokens)}
                  />
                </span>
                {apiValue != null && (
                  <span className="hidden min-[1000px]:inline">
                    <Stat
                      label="API value"
                      value={`$${Math.round(apiValue).toLocaleString()}${partial ? "+" : ""}`}
                    />
                  </span>
                )}
              </div>
            </TooltipTrigger>
            <TooltipContent side="bottom" className="max-w-xs">
              <p className="mb-1.5 font-semibold">History totals</p>
              <Line label="Chats" value={stats.session_count} />
              <Line label="Output tokens" value={stats.output_tokens} />
              <Line label="Thinking tokens" value={stats.thinking_tokens} />
              <Line label="Input tokens" value={stats.input_tokens} />
              <Line label="Cached tokens" value={stats.cached_tokens} />
              {costs && (
                <div className="mt-2 space-y-0.5">
                  <p className="font-semibold">
                    What this usage is worth at API rates
                  </p>
                  <MoneyLine
                    label="Costs the tools recorded"
                    value={costs.recorded_usd}
                  />
                  <MoneyLine
                    label="Estimated from token usage"
                    value={costs.estimated_usd ?? 0}
                  />
                  <p className="text-muted-foreground">
                    {costs.approximate_sessions > 0 &&
                      `${costs.approximate_sessions} chats estimated from totals only. `}
                    {costs.unpriced_sessions > 0 &&
                      `${costs.unpriced_sessions} chats still unpriced (see Settings).`}
                  </p>
                </div>
              )}
              <p className="mt-2 text-muted-foreground">
                Token and cost totals include agent runs. Input and cache totals
                include context sent again on each request.
              </p>
            </TooltipContent>
          </Tooltip>
        )}
        <span
          className="hidden items-center gap-1 text-xs tabular-nums text-muted-foreground min-[1300px]:flex"
          title={
            stats?.message_count_is_complete
              ? "Messages"
              : "Still counting older Codex chats in the background"
          }
        >
          <MessagesSquare size={13} />
          {stats?.message_count.toLocaleString() ?? "0"}
          {stats && !stats.message_count_is_complete && "+"}
        </span>
        <Link
          to="/spend"
          aria-label="Spending"
          title="What you paid vs API value"
          className={ICON_LINK}
          activeProps={{ className: "bg-accent text-foreground" }}
        >
          <Wallet size={16} />
        </Link>
        <ArchiveButton />
        <Button
          variant="ghost"
          size="icon"
          onClick={props.onThemeToggle}
          aria-label="Toggle theme"
          title="Toggle theme"
        >
          {props.theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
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
          <Settings size={17} />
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

function ArchiveButton() {
  const client = useQueryClient();
  const { data } = useQuery(queries.archive());
  const run = useMutation({
    mutationFn: api.archive.run,
    onSuccess: (stats) => client.setQueryData(queries.archive().queryKey, stats),
  });
  const last = data?.last_run;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          size="icon"
          onClick={() => run.mutate()}
          disabled={run.isPending}
          aria-label="Back up changed chats now"
        >
          <DatabaseBackup
            size={16}
            className={run.isPending ? "animate-pulse" : undefined}
          />
        </Button>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-xs">
        <div className="space-y-1">
          <p className="font-semibold">Backups run on their own</p>
          <p className="text-muted-foreground">
            Every chat, from every machine, is copied here when it changes, so
            history survives a tool deleting it (Claude Code removes chats
            after 30 days by default). Click to check for changes now.
          </p>
          {data && (
            <p className="pt-1 text-muted-foreground">
              {data.session_count.toLocaleString()} chats backed up ·{" "}
              {formatBytes(data.size_bytes)}
              {data.only_in_archive > 0 && (
                <>
                  <br />
                  {data.only_in_archive.toLocaleString()} exist only in the
                  backup now
                </>
              )}
              {last && (
                <>
                  <br />
                  Last run {ago(last.finished_at)}: +
                  {last.added} new, {last.updated} changed
                  {last.skipped ? `, ${last.skipped} waiting for offline machines` : ""}
                  {last.failed ? `, ${last.failed} failed` : ""}
                </>
              )}
              <br />
              {data.root}
            </p>
          )}
        </div>
      </TooltipContent>
    </Tooltip>
  );
}

function ago(iso: string) {
  const short = formatShortRelative(iso);
  if (short === "now") return "just now";
  return /[0-9][mhd]$/.test(short) ? `${short} ago` : `on ${short}`;
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <span className="inline-flex items-baseline gap-1.5 whitespace-nowrap">
      <span>{label}</span>
      <span className="font-medium tabular-nums text-foreground">{value}</span>
    </span>
  );
}
function MoneyLine({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex justify-between gap-4">
      <span>{label}</span>
      <span className="tabular-nums">
        ${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}
      </span>
    </div>
  );
}

function Line({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex justify-between gap-4">
      <span>{label}</span>
      <span className="tabular-nums">{value.toLocaleString()}</span>
    </div>
  );
}
