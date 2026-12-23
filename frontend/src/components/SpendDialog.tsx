import { useEffect, useMemo, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Wallet, X } from "lucide-react";
import { queries } from "@/lib/queries";
import { api } from "@/lib/api";
import type { SpendReport, Subscription } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";

/**
 * What was actually paid for subscriptions, next to what the same usage would
 * have cost at API prices. Payments come only from the ledger the user edits;
 * plans inferred from history arrive unconfirmed and without amounts.
 */
export function SpendDialog() {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Spending"
          title="What you paid vs API value"
        >
          <Wallet size={16} />
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 flex max-h-[88dvh] w-[calc(100vw-2rem)] max-w-3xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-border bg-background shadow-2xl outline-none">
          <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
            <div>
              <Dialog.Title className="text-base font-semibold">
                Spending
              </Dialog.Title>
              <Dialog.Description className="mt-0.5 text-[0.8125rem] text-muted-foreground">
                Subscriptions you paid, next to what the same usage would cost
                at API prices.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close">
                <X size={16} />
              </Button>
            </Dialog.Close>
          </div>
          {open && <SpendBody />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function SpendBody() {
  const client = useQueryClient();
  const { data, isLoading, error } = useQuery(queries.spend());
  const [draft, setDraft] = useState<Subscription[] | null>(null);
  useEffect(() => {
    if (data && draft === null) setDraft(data.ledger.subscriptions);
  }, [data, draft]);
  const save = useMutation({
    mutationFn: api.saveSubscriptions,
    onSuccess: (report) => {
      client.setQueryData(queries.spend().queryKey, report);
      setDraft(report.ledger.subscriptions);
    },
  });
  const dirty =
    data && draft
      ? JSON.stringify(draft) !== JSON.stringify(data.ledger.subscriptions)
      : false;

  if (isLoading || !data || !draft)
    return (
      <div className="p-5 text-[0.8125rem] text-muted-foreground">Loading…</div>
    );
  if (error)
    return (
      <div className="p-5 text-[0.8125rem] text-destructive">
        Could not load spending.
      </div>
    );

  const update = (index: number, patch: Partial<Subscription>) =>
    setDraft(draft.map((s, i) => (i === index ? { ...s, ...patch } : s)));

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
      <Totals report={data} />

      <section className="mt-5">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-[0.8125rem] font-semibold">Subscriptions</h3>
          {data.ledger.source === "inferred" && (
            <span className="text-[0.6875rem] text-muted-foreground">
              Inferred from your history. Check and fill in amounts.
            </span>
          )}
        </div>
        <div className="space-y-2">
          {draft.map((sub, index) => (
            <div
              key={index}
              className={cn(
                "rounded-lg border p-3",
                sub.confirmed ? "border-border" : "border-dashed border-border",
              )}
            >
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={sub.provider}
                  onChange={(e) => update(index, { provider: e.target.value })}
                  aria-label="Provider"
                  className="h-8 min-w-0 flex-1 rounded-md border border-input bg-background px-2 text-[0.8125rem] font-medium"
                />
                <input
                  value={sub.plan}
                  onChange={(e) => update(index, { plan: e.target.value })}
                  placeholder="Plan"
                  aria-label="Plan"
                  className="h-8 w-40 rounded-md border border-input bg-background px-2 text-[0.8125rem]"
                />
                <button
                  type="button"
                  onClick={() => setDraft(draft.filter((_, i) => i !== index))}
                  aria-label={`Remove ${sub.provider}`}
                  className="rounded p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                >
                  <Trash2 size={14} />
                </button>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[0.75rem] text-muted-foreground">
                <label className="flex items-center gap-1">
                  From
                  <input
                    type="month"
                    value={sub.start}
                    onChange={(e) => update(index, { start: e.target.value })}
                    className="h-7 rounded-md border border-input bg-background px-1.5 text-foreground"
                  />
                </label>
                <label className="flex items-center gap-1">
                  to
                  <input
                    type="month"
                    value={sub.end}
                    onChange={(e) => update(index, { end: e.target.value })}
                    className="h-7 rounded-md border border-input bg-background px-1.5 text-foreground"
                  />
                  {!sub.end && <span>(ongoing)</span>}
                </label>
                <label className="flex items-center gap-1">
                  Paid / month
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    value={sub.monthly_amount ?? ""}
                    placeholder="?"
                    onChange={(e) =>
                      update(index, {
                        monthly_amount:
                          e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                    className="h-7 w-20 rounded-md border border-input bg-background px-1.5 text-right tabular-nums text-foreground"
                  />
                </label>
                <input
                  value={sub.currency}
                  onChange={(e) =>
                    update(index, { currency: e.target.value.toUpperCase() })
                  }
                  aria-label="Currency"
                  maxLength={3}
                  className="h-7 w-14 rounded-md border border-input bg-background px-1.5 uppercase text-foreground"
                />
                <label className="ml-auto flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={sub.confirmed}
                    onChange={(e) =>
                      update(index, { confirmed: e.target.checked })
                    }
                  />
                  Confirmed
                </label>
              </div>
              {sub.note && (
                <p className="mt-1.5 text-[0.6875rem] text-muted-foreground">
                  {sub.note}
                </p>
              )}
            </div>
          ))}
        </div>
        <div className="mt-2 flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              setDraft([
                ...draft,
                {
                  provider: "",
                  plan: "",
                  start: new Date().toISOString().slice(0, 7),
                  end: "",
                  monthly_amount: null,
                  currency: draft[0]?.currency ?? "USD",
                  confirmed: true,
                  note: "",
                },
              ])
            }
          >
            <Plus size={13} /> Add subscription
          </Button>
          <Button
            size="sm"
            className="ml-auto"
            disabled={!dirty || save.isPending}
            onClick={() => save.mutate(draft)}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
        {save.error && (
          <p className="mt-2 text-[0.75rem] text-destructive">
            {String(save.error)}
          </p>
        )}
      </section>

      <MonthTable report={data} />
    </div>
  );
}

function money(amounts: Record<string, number>) {
  const entries = Object.entries(amounts);
  if (!entries.length) return "—";
  return entries
    .map(([currency, amount]) =>
      amount.toLocaleString(undefined, {
        style: "currency",
        currency: /^[A-Z]{3}$/.test(currency) ? currency : "USD",
        maximumFractionDigits: 2,
      }),
    )
    .join(" + ");
}

function usd(value: number) {
  return value.toLocaleString(undefined, {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  });
}

function Totals({ report }: { report: SpendReport }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div className="rounded-lg border border-border p-3">
        <div className="text-[0.6875rem] font-medium uppercase tracking-wider text-muted-foreground">
          Paid
        </div>
        <div className="mt-1 text-xl font-semibold tabular-nums">
          {money(report.total_paid)}
        </div>
        {report.months_missing_amounts > 0 && (
          <div className="mt-0.5 text-[0.6875rem] text-muted-foreground">
            {report.months_missing_amounts} months still without an amount
          </div>
        )}
      </div>
      <div className="rounded-lg border border-border p-3">
        <div className="text-[0.6875rem] font-medium uppercase tracking-wider text-muted-foreground">
          Same usage at API prices
        </div>
        <div className="mt-1 text-xl font-semibold tabular-nums">
          {usd(report.total_api_value_usd)}
        </div>
        <div className="mt-0.5 text-[0.6875rem] text-muted-foreground">
          Value, not money spent. Chats without priced usage count as $0.
        </div>
      </div>
    </div>
  );
}

function MonthTable({ report }: { report: SpendReport }) {
  const max = useMemo(
    () => Math.max(1, ...report.months.map((m) => m.api_value_usd)),
    [report.months],
  );
  return (
    <section className="mt-6">
      <h3 className="mb-2 text-[0.8125rem] font-semibold">By month</h3>
      <div className="overflow-x-auto">
        <table className="w-full text-[0.75rem]">
          <thead className="text-left text-muted-foreground">
            <tr className="border-b border-border">
              <th className="py-1.5 pr-3 font-medium">Month</th>
              <th className="py-1.5 pr-3 font-medium">Paid</th>
              <th className="py-1.5 pr-3 font-medium">API value</th>
              <th className="w-[38%] py-1.5 font-medium">Where it went</th>
            </tr>
          </thead>
          <tbody>
            {[...report.months].reverse().map((month) => (
              <tr
                key={month.month}
                className="border-b border-border/60 align-top"
              >
                <td className="py-2 pr-3 tabular-nums">{month.month}</td>
                <td className="py-2 pr-3 tabular-nums">
                  {money(month.paid)}
                  {month.unknown_paid.length > 0 && (
                    <div
                      className="text-[0.6875rem] text-muted-foreground"
                      title="Subscriptions active this month without an amount"
                    >
                      + {month.unknown_paid.join(", ")} ?
                    </div>
                  )}
                </td>
                <td className="py-2 pr-3 tabular-nums">
                  {usd(month.api_value_usd)}
                  <div className="mt-1 h-1.5 w-24 rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-foreground/70"
                      style={{
                        width: `${(month.api_value_usd / max) * 100}%`,
                      }}
                    />
                  </div>
                </td>
                <td className="py-2 text-muted-foreground">
                  {Object.entries(month.chats_by_provider)
                    .sort((a, b) => b[1] - a[1])
                    .map(([provider, chats]) => {
                      const value = month.api_value_by_provider[provider];
                      return (
                        <div key={provider}>
                          {provider}: {chats} chats
                          {value ? ` · ${usd(value)}` : ""}
                        </div>
                      );
                    })}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
