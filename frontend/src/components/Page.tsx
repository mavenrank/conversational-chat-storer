import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** The frame for non-chat pages: a scrolling column with a title row. */
export function Page({
  title,
  subtitle,
  actions,
  children,
  wide = false,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <div className="absolute inset-0 overflow-y-auto">
      <div className={cn("mx-auto px-4 pb-12 pt-5 sm:px-6", wide ? "max-w-6xl" : "max-w-5xl")}>
        <header className="mb-5 flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
            {subtitle && <p className="mt-0.5 text-[0.8125rem] text-muted-foreground">{subtitle}</p>}
          </div>
          {actions}
        </header>
        {children}
      </div>
    </div>
  );
}

/** A plain titled surface for lists. */
export function Panel({
  title,
  actions,
  children,
  className,
}: {
  title: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("rounded-[0.625rem] border border-border bg-card p-3", className)}>
      <header className="mb-2 flex items-center gap-2 px-1">
        <h2 className="flex-1 text-[0.8125rem] font-semibold">{title}</h2>
        {actions}
      </header>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-2 py-6 text-center text-xs text-muted-foreground">{children}</p>;
}
