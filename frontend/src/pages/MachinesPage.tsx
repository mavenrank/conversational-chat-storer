import { useMemo, useState, type ReactNode } from "react";
import { Link, useParams } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { CircleCheck, CircleOff, CirclePause, Laptop, Pencil, Plus, X } from "lucide-react";
import { queries } from "@/lib/queries";
import { api, ApiError } from "@/lib/api";
import { usePrefs } from "@/lib/prefs";
import type { DeviceEdit, DeviceStatus, SourceId, StatsMetric } from "@/lib/types";
import { formatRelative } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { SourceIcon } from "@/components/SourceIcon";
import { ChatRow } from "@/components/ChatRow";
import { Empty, Page, Panel } from "@/components/Page";
import { Segmented } from "@/components/charts/Charts";
import { METRICS, RANGES, SeriesChart } from "./StatsPage";

function pollLabel(seconds: number | null) {
  if (seconds == null) return null;
  if (seconds < 120) return `every ${Math.round(seconds)}s`;
  return `every ${Math.round(seconds / 60)} min`;
}

/** Online, offline or paused, always with an icon and a word, never colour alone. */
function Health({ device }: { device: DeviceStatus }) {
  const [Icon, label, tone] = !device.enabled
    ? [CirclePause, "Paused", "text-muted-foreground"]
    : device.online
      ? [CircleCheck, device.local ? "This machine" : "Online", "text-add"]
      : [CircleOff, "Offline", "text-muted-foreground"];
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs", tone)}>
      <Icon size={13} aria-hidden />
      {label}
    </span>
  );
}

/** `/machines`: every machine CCS reads, how it is polled and how much is backed up. */
export function MachinesPage() {
  const { data: devices, isLoading } = useQuery(queries.devices());
  return (
    <Page
      title="Machines"
      subtitle="Other machines are read over Tailscale, each at its own pace. Their chats stay on them; this machine keeps backups."
      actions={
        <DeviceDialog
          trigger={
            <Button size="sm" variant="secondary">
              <Plus size={14} /> Add machine
            </Button>
          }
        />
      }
    >
      {isLoading && <Empty>Loading machines…</Empty>}
      <div className="grid gap-4 md:grid-cols-2">
        {devices?.map((device) => (
          <DeviceCard key={device.name} device={device} />
        ))}
      </div>
    </Page>
  );
}

function DeviceCard({ device }: { device: DeviceStatus }) {
  const coverage = device.session_count ? Math.min(1, device.archived / device.session_count) : 0;
  const sources = Object.entries(device.sources).sort((a, b) => b[1] - a[1]);
  return (
    <section className="rounded-[0.625rem] border border-border bg-card p-4">
      <header className="flex items-start gap-3">
        <Laptop size={18} className="mt-0.5 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <Link
            to="/machines/$name"
            params={{ name: device.name }}
            className="text-[0.9375rem] font-semibold hover:underline"
          >
            {device.name}
          </Link>
          <p className="truncate text-xs text-muted-foreground">
            {device.local ? "Reads its own tools directly" : device.url}
          </p>
        </div>
        <Health device={device} />
        {!device.local && (
          <DeviceDialog
            device={device}
            trigger={
              <Button size="icon" variant="ghost" aria-label={`Edit ${device.name}`} title="Edit">
                <Pencil size={14} />
              </Button>
            }
          />
        )}
      </header>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-[0.8125rem]">
        <Fact label="Chats">{device.session_count.toLocaleString()}</Fact>
        <Fact label="Working now">{device.running || "–"}</Fact>
        <Fact label="Last chat">{formatRelative(device.last_chat_at) || "–"}</Fact>
        <Fact label={device.local ? "Version" : "Last read"}>
          {device.local ? device.version : formatRelative(device.last_seen) || "never"}
        </Fact>
        {!device.local && <Fact label="Polled">{pollLabel(device.poll_seconds)}</Fact>}
        {!device.local && <Fact label="Version">{device.version ?? "not reported"}</Fact>}
      </dl>

      {sources.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {sources.map(([source, count]) => (
            <li key={source} className="inline-flex items-center gap-1">
              <SourceIcon source={source as SourceId} className="h-3.5 w-3.5" />
              {count}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4">
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>Backed up here</span>
          <span className="tabular-nums">
            {device.archived.toLocaleString()} of {device.session_count.toLocaleString()}
          </span>
        </div>
        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full" style={{ width: `${coverage * 100}%`, background: "var(--series-1)" }} />
        </div>
      </div>

      {device.error && device.enabled && (
        <p className="mt-3 text-xs text-muted-foreground">
          Last error: <span className="text-foreground">{device.error}</span>
        </p>
      )}
    </section>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="truncate tabular-nums">{children}</dd>
    </div>
  );
}

/** Add a machine, or change one: address, poll pace, paused, token (write-only). */
function DeviceDialog({ device, trigger }: { device?: DeviceStatus; trigger: ReactNode }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(device?.name ?? "");
  const [url, setUrl] = useState(device?.url ?? "http://");
  const [poll, setPoll] = useState(String(device?.poll_seconds ?? 60));
  const [enabled, setEnabled] = useState(device?.enabled ?? true);
  const [token, setToken] = useState("");
  const [clearToken, setClearToken] = useState(false);
  const save = useMutation({
    mutationFn: () => {
      const edit: DeviceEdit = { url, poll_seconds: Number(poll), enabled };
      if (clearToken) edit.token = "";
      else if (token) edit.token = token;
      return api.saveDevice(name.trim(), edit);
    },
    onSuccess: (devices) => {
      client.setQueryData(queries.devices().queryKey, devices);
      setToken("");
      setOpen(false);
    },
  });
  const slow = Number(poll) >= 300;
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) save.reset();
      }}
    >
      <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-border bg-background p-5 shadow-2xl outline-none">
          <div className="flex items-center justify-between">
            <Dialog.Title className="text-base font-semibold">
              {device ? `Edit ${device.name}` : "Add a machine"}
            </Dialog.Title>
            <Dialog.Close asChild>
              <Button size="icon" aria-label="Close">
                <X size={16} />
              </Button>
            </Dialog.Close>
          </div>
          <Dialog.Description className="mt-1 text-[0.8125rem] text-muted-foreground">
            The machine runs its own CCS on its Tailscale address. CCS only reads from it.
          </Dialog.Description>
          <form
            className="mt-4 space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              save.mutate();
            }}
          >
            {!device && (
              <Field label="Name">
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="friday-mba" className={INPUT} required />
              </Field>
            )}
            <Field label="Address">
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://100.x.y.z:8787" className={INPUT} required />
            </Field>
            <Field label="Read its chat list every (seconds)">
              <input type="number" min={10} max={3600} value={poll} onChange={(e) => setPoll(e.target.value)} className={INPUT} />
              <span className="mt-1 block text-xs text-muted-foreground">
                {slow
                  ? "A slow pace is gentle on old or fragile machines."
                  : "Use 300 or more for an old or fragile machine."}
              </span>
            </Field>
            <Field label="Token">
              <input
                type="password"
                autoComplete="off"
                value={token}
                disabled={clearToken}
                onChange={(e) => setToken(e.target.value)}
                placeholder={device?.has_token ? "Set; leave empty to keep it" : "Not needed inside your tailnet"}
                className={INPUT}
              />
              {device?.has_token && (
                <label className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                  <input type="checkbox" checked={clearToken} onChange={(e) => setClearToken(e.target.checked)} />
                  Remove the token
                </label>
              )}
            </Field>
            <label className="flex items-center gap-2 text-[0.8125rem]">
              <input type="checkbox" checked={!enabled} onChange={(e) => setEnabled(!e.target.checked)} />
              Pause reading this machine (its chats stay listed)
            </label>
            {save.error && (
              <p className="text-xs text-destructive">
                {save.error instanceof ApiError ? save.error.message : "Could not save."}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <Dialog.Close asChild>
                <Button type="button" variant="ghost" size="sm">
                  Cancel
                </Button>
              </Dialog.Close>
              <Button type="submit" size="sm" variant="secondary" disabled={save.isPending}>
                Save
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

const INPUT =
  "h-8 w-full rounded-md border border-border bg-transparent px-2 text-[0.8125rem] outline-none focus:border-ring disabled:opacity-50";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs text-muted-foreground">{label}</span>
      {children}
    </label>
  );
}

/** `/machines/$name`: one machine's activity and chats. */
export function MachinePage() {
  const { name } = useParams({ from: "/machines/$name" });
  const { data: devices } = useQuery(queries.devices());
  const { includeSubagents, showApprovalReviews } = usePrefs();
  const { data: sessions } = useQuery(
    queries.sessions({ sources: undefined, includeSubagents, includeApprovalReviews: showApprovalReviews }),
  );
  const [days, setDays] = useState(90);
  const [metric, setMetric] = useState<StatsMetric>("prompts");
  const device = devices?.find((d) => d.name === name);
  const chats = useMemo(
    () =>
      (sessions ?? [])
        .filter((s) => (device?.local ? s.device == null : s.device === name))
        .sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""))
        .slice(0, 60),
    [sessions, device, name],
  );
  if (devices && !device)
    return (
      <Page title={name}>
        <Empty>CCS doesn't know a machine called {name}.</Empty>
      </Page>
    );
  return (
    <Page
      wide
      title={name}
      subtitle={device && <Health device={device} />}
      actions={<Segmented label="Range" value={days} options={RANGES} onChange={setDays} />}
    >
      {device && (
        <div className="mb-4">
          <DeviceCard device={device} />
        </div>
      )}
      <div className="mb-3">
        <Segmented label="Measure" value={metric} options={METRICS} onChange={setMetric} />
      </div>
      <SeriesChart days={days} by="source" metric={metric} device={name.toLowerCase()} />
      <Panel title={`Recent chats · ${chats.length}`} className="mt-4">
        {chats.length ? (
          <div className="grid gap-x-3 md:grid-cols-2">
            {chats.map((s) => (
              <ChatRow key={s.id} session={s} />
            ))}
          </div>
        ) : (
          <Empty>No chats from this machine.</Empty>
        )}
      </Panel>
    </Page>
  );
}
