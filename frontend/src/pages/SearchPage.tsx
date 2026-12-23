import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { queries } from "@/lib/queries";
import { chatPath, useTabs } from "@/lib/tabs";
import { wantsNewBrowserTab } from "@/lib/navigation";
import { markTitle, PART_LABEL, splitSnippet } from "@/lib/search";
import { Marked } from "@/components/Marked";
import type { SearchResult, SourceId } from "@/lib/types";
import { SOURCE_STYLE } from "@/lib/sources";
import { formatShortRelative } from "@/lib/format";
import { Empty, Page } from "@/components/Page";
import { Segmented } from "@/components/charts/Charts";
import { SourceIcon } from "@/components/SourceIcon";
import { RANGES } from "./StatsPage";

export type SearchPageSearch = {
  q?: string;
  source?: string;
  device?: string;
  days?: number;
};

const SEARCH_RANGES = [{ value: 0, label: "All time" }, ...RANGES];

export function validateSearchPage(search: Record<string, unknown>): SearchPageSearch {
  const days = Number(search.days);
  const text = (value: unknown) => (typeof value === "string" && value ? value : undefined);
  return {
    q: text(search.q),
    source: text(search.source),
    device: text(search.device),
    days: RANGES.some((r) => r.value === days) ? days : undefined,
  };
}

function sinceOf(days: number | undefined) {
  if (!days) return undefined;
  return new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
}

/** `/search`: every chat's prompts, answers and work, from the local index. */
export function SearchPage() {
  const search = useSearch({ from: "/search" });
  const navigate = useNavigate({ from: "/search" });
  const [text, setText] = useState(search.q ?? "");
  const input = useRef<HTMLInputElement>(null);

  // The URL follows the box after a short pause, so each keystroke isn't a request.
  useEffect(() => setText(search.q ?? ""), [search.q]);
  useEffect(() => {
    const next = text.trim() || undefined;
    if (next === search.q) return;
    const timer = setTimeout(
      () => void navigate({ search: (prev) => ({ ...prev, q: next }), replace: true }),
      200,
    );
    return () => clearTimeout(timer);
  }, [text, search.q, navigate]);
  useEffect(() => input.current?.focus(), []);

  const params = useMemo(
    () => ({
      q: search.q ?? "",
      source: search.source ? [search.source] : undefined,
      device: search.device,
      since: sinceOf(search.days),
      limit: 60,
    }),
    [search.q, search.source, search.device, search.days],
  );
  const { data, isFetching, error } = useQuery(queries.search(params));
  const { data: sources } = useQuery(queries.sources());
  const { data: devices } = useQuery(queries.devices());
  const set = (patch: Partial<SearchPageSearch>) =>
    void navigate({ search: (prev) => ({ ...prev, ...patch }), replace: true });

  const toolOptions = [
    { value: "", label: "All tools" },
    ...(sources ?? [])
      .filter((s) => s.session_count > 0)
      .map((s) => ({ value: s.id as string, label: SOURCE_STYLE[s.id]?.label ?? s.display_name })),
  ];
  const short = (search.q ?? "").length > 0 && (search.q ?? "").length < 3;

  return (
    <Page
      title="Search"
      subtitle="Prompts, answers, commands, file paths and agent tasks across every chat this machine has backed up or can read."
    >
      <label className="flex h-10 items-center gap-2 rounded-lg border border-border bg-card px-3 focus-within:ring-2 focus-within:ring-ring">
        <Search size={16} className="shrink-0 text-muted-foreground" />
        <input
          ref={input}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Search chats"
          aria-label="Search chats"
          className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
        />
        {isFetching && <span className="text-xs text-muted-foreground">Searching…</span>}
      </label>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {toolOptions.length > 2 && (
          <Segmented
            label="Tool"
            value={search.source ?? ""}
            options={toolOptions}
            onChange={(value) => set({ source: value || undefined })}
          />
        )}
        {devices && devices.length > 1 && (
          <select
            aria-label="Machine"
            value={search.device ?? ""}
            onChange={(e) => set({ device: e.target.value || undefined })}
            className="h-7 rounded-md border border-border bg-background px-2 text-xs"
          >
            <option value="">All machines</option>
            {devices.map((d) => (
              <option key={d.name} value={d.local ? "local" : d.name}>
                {d.local ? `${d.name} (this machine)` : d.name}
              </option>
            ))}
          </select>
        )}
        <Segmented
          label="Range"
          value={search.days ?? 0}
          options={SEARCH_RANGES}
          onChange={(value) => set({ days: value || undefined })}
        />
      </div>

      {data && !data.ready && (
        <p className="mt-3 text-xs text-muted-foreground">
          Building the search index: {data.progress[0].toLocaleString()} of{" "}
          {data.progress[1].toLocaleString()} chats so far. Results fill in as it goes.
        </p>
      )}
      {error && <p className="mt-3 text-xs text-destructive">Search failed. Try again.</p>}

      <div className="mt-4 space-y-2">
        {!search.q ? (
          <Empty>Type at least three letters. Titles match from two.</Empty>
        ) : data && data.results.length === 0 ? (
          <Empty>{short ? "Only titles match with two letters." : "No chats match."}</Empty>
        ) : (
          data?.results.map((result) => (
            <ResultCard key={result.session.id} result={result} query={data.query} />
          ))
        )}
        {data?.truncated && (
          <p className="px-2 pt-2 text-xs text-muted-foreground">
            Showing the best matches. Narrow the search to see more.
          </p>
        )}
      </div>
    </Page>
  );
}

function ResultCard({ result, query }: { result: SearchResult; query: string }) {
  const navigate = useNavigate();
  const { session } = result;
  const open = (turn: number | undefined, event: React.MouseEvent) => {
    const search = turn === undefined ? {} : { turn };
    if (wantsNewBrowserTab(event)) {
      const suffix = turn === undefined ? "" : `?turn=${turn}`;
      window.open(chatPath(session.id) + suffix, "_blank", "noopener");
      return;
    }
    useTabs.getState().open(session);
    void navigate({ to: "/chat/$chatId", params: { chatId: session.id }, search });
  };
  const meta = [
    session.project?.name,
    session.device ?? null,
    `${session.user_message_count} prompt${session.user_message_count === 1 ? "" : "s"}`,
  ].filter(Boolean);
  return (
    <article className="rounded-[0.625rem] border border-border bg-card">
      <button
        type="button"
        onClick={(e) => open(undefined, e)}
        onAuxClick={(e) => e.button === 1 && open(undefined, e)}
        className="flex w-full items-center gap-2.5 rounded-t-[0.625rem] px-3 py-2 text-left hover:bg-accent"
      >
        <SourceIcon source={session.source as SourceId} className="h-4 w-4 shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[0.8125rem] font-medium">
            {result.in_title ? <Marked parts={markTitle(session.title, query)} /> : session.title || session.id}
          </span>
          <span className="block truncate text-xs text-muted-foreground">{meta.join(" · ")}</span>
        </span>
        <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
          {formatShortRelative(session.updated_at)}
        </span>
      </button>
      {result.hits.length > 0 && (
        <ul className="border-t border-border py-1">
          {result.hits.map((hit, i) => (
            <li key={`${hit.turn}-${hit.part}-${i}`}>
              <button
                type="button"
                onClick={(e) => open(hit.turn, e)}
                onAuxClick={(e) => e.button === 1 && open(hit.turn, e)}
                className="flex w-full gap-3 px-3 py-1.5 text-left hover:bg-accent"
              >
                <span className="w-[7.5rem] shrink-0 whitespace-nowrap text-xs text-muted-foreground">
                  Turn {hit.turn + 1} · {PART_LABEL[hit.part] ?? hit.part}
                </span>
                <span
                  className={
                    "min-w-0 flex-1 break-words text-xs leading-relaxed " +
                    (hit.part === "work" ? "font-mono" : "")
                  }
                >
                  <Marked parts={splitSnippet(hit.snippet)} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
