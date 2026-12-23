/** Search snippets arrive as plain text with matches between \x02 and \x03. */

export const HIT_START = "\u0002";
export const HIT_END = "\u0003";

export type SnippetPart = { text: string; hit: boolean };

/**
 * Splits a snippet into plain and matched runs. The parts are rendered as
 * text nodes, never as HTML, so chat content can't inject markup.
 */
export function splitSnippet(snippet: string): SnippetPart[] {
  const parts: SnippetPart[] = [];
  let hit = false;
  let run = "";
  const flush = () => {
    if (run) parts.push({ text: run, hit });
    run = "";
  };
  for (const char of snippet) {
    if (char === HIT_START || char === HIT_END) {
      flush();
      hit = char === HIT_START;
    } else run += char;
  }
  flush();
  return parts;
}

/** Titles have no markers: find the needle case-insensitively. */
export function markTitle(title: string, needle: string): SnippetPart[] {
  const query = needle.trim().toLowerCase();
  if (!query) return [{ text: title, hit: false }];
  const lower = title.toLowerCase();
  const parts: SnippetPart[] = [];
  let at = 0;
  for (let found = lower.indexOf(query); found >= 0; found = lower.indexOf(query, at)) {
    if (found > at) parts.push({ text: title.slice(at, found), hit: false });
    parts.push({ text: title.slice(found, found + query.length), hit: true });
    at = found + query.length;
  }
  if (at < title.length) parts.push({ text: title.slice(at), hit: false });
  return parts;
}

export const PART_LABEL: Record<string, string> = {
  prompt: "Prompt",
  answer: "Answer",
  work: "Work",
};
