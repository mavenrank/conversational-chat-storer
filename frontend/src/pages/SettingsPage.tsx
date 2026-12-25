import type { ReactNode } from "react";
import { Link, useParams } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Moon, Sun } from "lucide-react";
import { queries } from "@/lib/queries";
import { api } from "@/lib/api";
import { usePrefs } from "@/lib/prefs";
import { useInstallPrompt } from "@/lib/install";
import { formatBytes, formatShortRelative } from "@/lib/format";
import { SOURCE_STYLE } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { Page } from "@/components/Page";
import { Segmented } from "@/components/charts/Charts";
import { SourceIcon } from "@/components/SourceIcon";
import { Button } from "@/components/ui/button";

export const SETTINGS_SECTIONS = [
  { id: "general", label: "General" },
  { id: "appearance", label: "Appearance" },
  { id: "sources", label: "Sources" },
  { id: "machines", label: "Machines" },
  { id: "data", label: "Data and pricing" },
] as const;

export type SettingsSection = (typeof SETTINGS_SECTIONS)[number]["id"];

/** `/settings/$section`: one form per section, each with its own URL. */
export function SettingsPage() {
  const { section } = useParams({ from: "/settings/$section" });
  const current = SETTINGS_SECTIONS.find((s) => s.id === section) ?? SETTINGS_SECTIONS[0];
  return (
    <Page title="Settings">
      <div className="flex flex-col gap-6 md:flex-row">
        <nav aria-label="Settings sections" className="flex shrink-0 gap-1 md:w-44 md:flex-col">
          {SETTINGS_SECTIONS.map((s) => (
            <Link
              key={s.id}
              to="/settings/$section"
              params={{ section: s.id }}
              className={cn(
                "rounded-md px-2.5 py-1.5 text-[0.8125rem] text-muted-foreground hover:bg-accent hover:text-foreground",
                s.id === current.id && "bg-accent font-medium text-foreground",
              )}
            >
              {s.label}
            </Link>
          ))}
        </nav>
        <div className="min-w-0 max-w-2xl flex-1 space-y-6">
          {current.id === "general" && <General />}
          {current.id === "appearance" && <Appearance />}
          {current.id === "sources" && <Sources />}
          {current.id === "machines" && <Machines />}
          {current.id === "data" && <Data />}
        </div>
      </div>
    </Page>
  );
}

function Section({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3 rounded-[0.625rem] border border-border bg-card p-4" aria-label={title}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[0.8125rem] font-semibold">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

function Toggle({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  hint: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 text-[0.8125rem]">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 accent-[hsl(var(--primary))]"
      />
      <span>
        {label}
        <span className="mt-1 block text-xs text-muted-foreground">{hint}</span>
      </span>
    </label>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 text-[0.8125rem]">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right tabular-nums">{children}</span>
    </div>
  );
}

const SHORTCUTS = [
  ["Ctrl+K", "Go to a chat or page"],
  ["Ctrl+F", "Find in the open chat"],
  ["Ctrl+B", "Hide or show history"],
  ["Ctrl+Tab", "Next tab (Shift for previous)"],
  ["Ctrl+W", "Close the tab"],
  ["Ctrl+click", "Open in a new browser tab"],
];

function General() {
  const prefs = usePrefs();
  const install = useInstallPrompt();
  return (
    <>
      <Section title="History">
        <Toggle
          checked={prefs.includeSubagents}
          onChange={(value) => prefs.set({ includeSubagents: value })}
          label="Show agent runs in history"
          hint="Include delegated tasks beside your chats."
        />
        <Toggle
          checked={prefs.showApprovalReviews}
          onChange={(value) => prefs.set({ showApprovalReviews: value })}
          label="Show approval reviews"
          hint="Show Codex Guardian reviews separately from delegated agents. Their costs remain included."
        />
      </Section>
      <Section title="App">
        {install.installed ? (
          <p className="text-[0.8125rem] text-muted-foreground">CCS is installed as an app on this computer.</p>
        ) : install.available ? (
          <div className="flex items-center justify-between gap-4">
            <p className="text-[0.8125rem] text-muted-foreground">
              Install CCS as an app: its own window, in the taskbar and Start menu.
            </p>
            <Button size="sm" variant="secondary" onClick={install.prompt}>
              <Download size={14} />
              Install
            </Button>
          </div>
        ) : (
          <p className="text-[0.8125rem] text-muted-foreground">
            To install CCS as an app, open it at http://127.0.0.1:8787 in Chrome or Edge and use the
            install icon in the address bar.
          </p>
        )}
      </Section>
      <Section title="Keyboard">
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5 text-[0.8125rem]">
          {SHORTCUTS.map(([keys, what]) => (
            <div key={keys} className="contents">
              <dt>
                <kbd className="rounded border border-border px-1.5 py-0.5 text-xs">{keys}</kbd>
              </dt>
              <dd className="text-muted-foreground">{what}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </>
  );
}

function Appearance() {
  const prefs = usePrefs();
  return (
    <Section title="Appearance">
      <div className="flex items-center justify-between gap-4">
        <span className="text-[0.8125rem] text-muted-foreground">Theme</span>
        <div className="flex gap-1 rounded-lg border border-border p-1">
          {(["light", "dark"] as const).map((theme) => (
            <Button
              key={theme}
              size="sm"
              variant={prefs.theme === theme ? "secondary" : "ghost"}
              aria-pressed={prefs.theme === theme}
              onClick={() => prefs.set({ theme })}
            >
              {theme === "light" ? <Sun size={14} /> : <Moon size={14} />}
              {theme === "light" ? "Light" : "Dark"}
            </Button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="text-[0.8125rem] text-muted-foreground">Chats show</span>
        <Segmented
          label="Chat layout"
          value={prefs.chatLayout}
          options={[
            { value: "turns", label: "Turns" },
            { value: "records", label: "Every record" },
          ]}
          onChange={(chatLayout) => prefs.set({ chatLayout })}
        />
      </div>
      <Row label="Typeface">Geist Sans</Row>
    </Section>
  );
}

function Sources() {
  const { data } = useQuery(queries.sources());
  return (
    <Section title="Sources on this machine">
      <p className="text-xs text-muted-foreground">
        Where CCS reads each tool's history. Other machines report their own.
      </p>
      <ul className="divide-y divide-border">
        {(data ?? []).map((source) => (
          <li key={source.id} className="flex items-start gap-3 py-2">
            <SourceIcon source={source.id} className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="min-w-0 flex-1">
              <span className="block text-[0.8125rem] font-medium">
                {SOURCE_STYLE[source.id]?.label ?? source.display_name}
              </span>
              <span className="block break-all text-xs text-muted-foreground">{source.root}</span>
              {source.error && <span className="block text-xs text-destructive">{source.error}</span>}
            </span>
            <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
              {source.available ? `${source.session_count.toLocaleString()} chats` : "Not found"}
            </span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Machines() {
  const { data } = useQuery(queries.devices());
  return (
    <Section title="Machines">
      <p className="text-xs text-muted-foreground">
        Add a machine, change how often it is read, or turn it off on the{" "}
        <Link to="/machines" className="underline underline-offset-2 hover:text-foreground">
          Machines page
        </Link>
        .
      </p>
      <ul className="divide-y divide-border">
        {(data ?? []).map((device) => (
          <li key={device.name} className="flex items-center justify-between gap-3 py-2 text-[0.8125rem]">
            <Link
              to="/machines/$name"
              params={{ name: device.name }}
              className="font-medium hover:underline"
            >
              {device.name}
              {device.local && <span className="font-normal text-muted-foreground"> (this machine)</span>}
            </Link>
            <span className="text-xs text-muted-foreground">
              {device.local
                ? "Read directly"
                : [
                    device.enabled === false ? "Off" : device.online ? "Online" : "Offline",
                    device.poll_seconds ? `every ${device.poll_seconds}s` : null,
                    device.last_seen ? `seen ${formatShortRelative(device.last_seen)}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Data() {
  const client = useQueryClient();
  const { data: archive } = useQuery(queries.archive());
  const { data: search } = useQuery(queries.searchStatus());
  const { data: costs, error: costError } = useQuery(queries.costs());
  const backup = useMutation({
    mutationFn: api.archive.run,
    onSuccess: (stats) => client.setQueryData(queries.archive().queryKey, stats),
  });
  const refresh = useMutation({
    mutationFn: api.refreshCosts,
    onSuccess: (result) => client.setQueryData(queries.costs().queryKey, result),
  });
  return (
    <>
      <Section title="Backups">
        <p className="text-xs text-muted-foreground">
          Every chat, from every machine, is copied here when it changes, so history survives a
          tool deleting it (Claude Code removes chats after 30 days by default).
        </p>
        {archive && (
          <>
            <Row label="Chats backed up">{archive.session_count.toLocaleString()}</Row>
            <Row label="Only in the backup now">{archive.only_in_archive.toLocaleString()}</Row>
            <Row label="Size">{formatBytes(archive.size_bytes)}</Row>
            <Row label="Folder">
              <span className="break-all text-xs">{archive.root}</span>
            </Row>
          </>
        )}
        <Button size="sm" variant="secondary" onClick={() => backup.mutate()} disabled={backup.isPending}>
          {backup.isPending ? "Checking…" : "Back up changed chats now"}
        </Button>
      </Section>
      <Section title="Search index">
        {search ? (
          <>
            <Row label="Status">
              {search.ready
                ? "Up to date"
                : `Indexing: ${search.progress[0].toLocaleString()} of ${search.progress[1].toLocaleString()}`}
            </Row>
            <Row label="Size">{formatBytes(search.size_bytes)}</Row>
          </>
        ) : (
          <p className="text-xs text-muted-foreground">Loading…</p>
        )}
        <p className="text-xs text-muted-foreground">
          Built from the backups, so it covers every machine. Kept next to them in search.sqlite and
          rebuilt on its own if deleted.
        </p>
      </Section>
      <Section
        title="Costs and pricing"
        actions={
          <Button
            size="sm"
            variant="ghost"
            onClick={() => refresh.mutate()}
            disabled={refresh.isPending || costs?.running}
          >
            Recheck
          </Button>
        }
      >
        {(costError || refresh.error || costs?.error) && (
          <p className="text-xs text-destructive">
            Could not finish updating costs. Use Recheck to try again.
          </p>
        )}
        {!costs ? (
          <p className="text-xs text-muted-foreground">Loading costs…</p>
        ) : (
          <>
            <Row label="Recorded by sources">
              {costs.updated_at == null ? "Calculating…" : `$${costs.recorded_usd.toFixed(2)}`}
            </Row>
            <Row label="API estimates for other chats">
              {costs.estimated_usd == null
                ? costs.updated_at == null
                  ? "Calculating…"
                  : "Unavailable"
                : `$${costs.estimated_usd.toFixed(2)}`}
            </Row>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {costs.running
                ? `Calculating: ${costs.processed_sessions} of ${costs.session_count} chats and agent runs.`
                : `${costs.estimated_sessions} chats estimated (${costs.approximate_sessions} from totals only) · ${costs.no_usage_sessions} recorded no usage · ${costs.unpriced_sessions} incomplete or unpriced.`}{" "}
              Estimates use current standard text API rates, including per-request context tiers.
              They are not subscription charges or historical invoices; tool fees and other billing
              modifiers are excluded. What you actually paid is on the{" "}
              <Link to="/spend" className="underline underline-offset-2 hover:text-foreground">
                Spending page
              </Link>
              .
            </p>
            {costs.unpriced_models.length > 0 && (
              <details className="text-xs text-muted-foreground">
                <summary className="cursor-pointer">Models no price list covers</summary>
                <p className="mt-2 break-words leading-relaxed">{costs.unpriced_models.join(", ")}</p>
              </details>
            )}
            {costs.included_models.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Included in plans, not sold on the API: {costs.included_models.join(", ")}.
              </p>
            )}
            {costs.failed_sessions > 0 && (
              <p className="text-xs text-destructive">
                {costs.failed_sessions} chats could not be read. Recheck to retry.
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              Prices from public lists, updated daily ({costs.rates_verified_at}):{" "}
              <span className="inline-flex flex-wrap gap-x-2">
                {costs.sources.map((source) => (
                  <a
                    key={source.name}
                    href={source.url}
                    target="_blank"
                    rel="noreferrer"
                    className="underline underline-offset-2 hover:text-foreground"
                  >
                    {source.name}
                  </a>
                ))}
              </span>
            </p>
          </>
        )}
      </Section>
    </>
  );
}
