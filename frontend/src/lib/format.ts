/** Small formatting helpers shared across the UI. */

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatTokens(tokens: number): string {
  if (tokens < 1000) return String(tokens);
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}

export function formatCost(cost: number | null): string | null {
  if (cost == null || cost === 0) return null;
  return cost < 0.01 ? `$${cost.toFixed(4)}` : `$${cost.toFixed(2)}`;
}

export function formatDuration(ms: number | null): string | null {
  if (ms == null || ms < 0) return null;
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const minutes = Math.floor(ms / 60_000);
  return `${minutes}m ${Math.round((ms % 60_000) / 1000)}s`;
}

/** Absolute time — the user asked to see exactly when things were sent. */
export function parseTimestamp(iso: string): Date {
  // Older backups used naive UTC; current API responses explicitly end in Z.
  const value = iso.trim();
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`);
}

export function formatTime(iso: string | null): string {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString([], {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

export function formatRelative(iso: string | null): string {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "";
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (seconds < -60) return formatDateTime(iso);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 604800) return `${Math.floor(seconds / 86400)}d ago`;
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

/** Compact relative time for dense lists: "now", "5m", "3h", "2d", "Dec 4". */
export function formatShortRelative(iso: string | null): string {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "";
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (seconds < 60) return "now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  if (seconds < 604800) return `${Math.floor(seconds / 86400)}d`;
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString([], {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "2-digit" }),
  });
}

/** Calendar bucket for history headings, in the viewer's local time. */
export function dateGroup(iso: string | null, now = new Date()): string {
  if (!iso) return "Undated";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "Undated";
  const startOfToday = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate(),
  );
  const day = 86_400_000;
  const delta = startOfToday.getTime() - date.getTime();
  if (delta <= 0) return "Today";
  if (delta <= day) return "Yesterday";
  if (delta <= 6 * day) return "Previous 7 days";
  if (delta <= 29 * day) return "Previous 30 days";
  return date.toLocaleDateString([], {
    month: "long",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
}

export function cn(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

/**
 * A moment, as short as it can be while staying exact to the minute:
 * "7:14 pm" today, "23 Dec, 7:14 pm" this year, "23 Dec 2025, 7:14 pm" before.
 */
export function formatWhen(iso: string | null, now = new Date()): string {
  if (!iso) return "";
  const date = parseTimestamp(iso);
  if (Number.isNaN(date.getTime())) return "";
  const time = date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return time;
  const day = date.toLocaleDateString([], {
    day: "numeric",
    month: "short",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
  return `${day}, ${time}`;
}
