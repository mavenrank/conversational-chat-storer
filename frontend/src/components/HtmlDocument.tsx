import { useState } from "react";
import { Code2, Eye, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Agents in T3 Code can send whole HTML documents (html_preview, artifacts,
 * written .html files). Transcripts are untrusted input, so a document is never
 * injected into this app's page. It is shown as source by default; the optional
 * preview renders in a fully sandboxed frame: no scripts, forms, popups,
 * navigation or same-origin access, and a CSP that blocks every network load so
 * a document cannot call this app's API or any outside host.
 */
const LOCKDOWN = [
  "default-src 'none'",
  "style-src 'unsafe-inline'",
  "img-src data:",
  "font-src data:",
  "media-src data:",
].join("; ");

export function lockedDocument(html: string): string {
  const meta = `<meta http-equiv="Content-Security-Policy" content="${LOCKDOWN}">`;
  // The policy must precede any content, so it always goes first.
  return /<head[^>]*>/i.test(html)
    ? html.replace(/<head[^>]*>/i, (head) => `${head}${meta}`)
    : `${meta}${html}`;
}

export function looksLikeHtmlDocument(text: string): boolean {
  const start = text.trimStart().slice(0, 200).toLowerCase();
  return start.startsWith("<!doctype html") || start.startsWith("<html");
}

/** Finds an HTML document in a generic tool call's input or output. */
export function findHtml(input: Record<string, unknown>, output: string): string | null {
  for (const key of ["html", "content", "document", "source"]) {
    const value = input?.[key];
    if (typeof value === "string" && (key === "html" || looksLikeHtmlDocument(value)))
      return value;
  }
  return output && looksLikeHtmlDocument(output) ? output : null;
}

export function HtmlDocument({ html }: { html: string }) {
  const [mode, setMode] = useState<"code" | "preview">("code");
  return (
    <div>
      <div className="flex items-center gap-2 border-b border-border px-4 py-1.5">
        <span className="text-[0.6875rem] font-medium text-muted-foreground">HTML document</span>
        <div className="ml-auto flex items-center rounded-md border border-border p-0.5">
          {(
            [
              ["code", Code2, "Source"],
              ["preview", Eye, "Preview"],
            ] as const
          ).map(([value, Icon, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setMode(value)}
              aria-pressed={mode === value}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2 py-0.5 text-[0.6875rem]",
                mode === value
                  ? "bg-accent text-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon size={12} />
              {label}
            </button>
          ))}
        </div>
      </div>
      {mode === "code" ? (
        <pre className="max-h-[30rem] overflow-auto whitespace-pre px-4 py-3 text-[0.7812rem] leading-[1.7] text-foreground/75">
          {html}
        </pre>
      ) : (
        <div>
          <iframe
            title="Sandboxed HTML preview"
            sandbox=""
            referrerPolicy="no-referrer"
            srcDoc={lockedDocument(html)}
            className="h-[28rem] w-full border-0 bg-white"
          />
          <p className="flex items-center gap-1.5 px-4 py-1.5 text-[0.6875rem] text-muted-foreground">
            <ShieldCheck size={12} />
            Static preview: scripts, forms and network requests are blocked.
          </p>
        </div>
      )}
    </div>
  );
}
