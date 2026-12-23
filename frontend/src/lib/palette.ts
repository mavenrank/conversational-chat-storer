/** Ranking for the Ctrl+K palette: chat titles, best match first. */

type Titled = { title: string; updated_at: string | null };

/**
 * Chats whose title has every word of `query`. A title that starts with the
 * query beats one where a word starts with it, which beats a match anywhere;
 * ties go to the most recent chat.
 */
export function rankTitles<T extends Titled>(items: readonly T[], query: string, limit = 8): T[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const words = needle.split(/\s+/);
  const scored: { item: T; score: number; at: string }[] = [];
  for (const item of items) {
    const title = item.title.toLowerCase();
    if (!words.every((w) => title.includes(w))) continue;
    const score = title.startsWith(needle)
      ? 0
      : new RegExp(`(^|[^\\p{L}\\p{N}])${escape(needle)}`, "u").test(title)
        ? 1
        : title.includes(needle)
          ? 2
          : 3;
    scored.push({ item, score, at: item.updated_at ?? "" });
  }
  scored.sort((a, b) => a.score - b.score || (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
  return scored.slice(0, limit).map((s) => s.item);
}

function escape(text: string) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
