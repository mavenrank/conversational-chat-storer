/** Model ids as people say them, and which tool's logo goes with each. */

import type { SourceId } from "./types";

const FAMILIES: [RegExp, string][] = [
  [/^claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d+))?/i, "claude"],
];

function title(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

/**
 * "claude-opus-5-5" → "Opus 5.5", "claude-sonnet-4-5-20250929" → "Sonnet 4.5",
 * "gpt-5.5-codex" → "GPT-5.5 Codex". Unknown ids come back unchanged.
 */
export function modelLabel(model: string): string {
  const id = model.trim();
  for (const [pattern] of FAMILIES) {
    const match = id.match(pattern);
    // A third number is a minor version only when short (not a date stamp).
    if (match) {
      const minor = match[3] && match[3].length <= 2 ? `.${match[3]}` : "";
      return `${title(match[1].toLowerCase())} ${match[2]}${minor}`;
    }
  }
  const gpt = id.match(/^gpt-([\w.]+?)(?:-(codex|mini|nano|pro|max|sol|luna|terra))*$/i);
  if (gpt) {
    const suffixes = id
      .slice(4 + gpt[1].length)
      .split("-")
      .filter(Boolean)
      .map(title);
    return [`GPT-${gpt[1]}`, ...suffixes].join(" ");
  }
  const gemini = id.match(/^gemini-([\w.]+)-(pro|flash|flash-lite)/i);
  if (gemini) return `Gemini ${gemini[1]} ${gemini[2].split("-").map(title).join(" ")}`;
  return id;
}

/** The tool whose logo fits a model id, when it is clear. */
export function modelSource(model: string): SourceId | null {
  const id = model.toLowerCase();
  if (id.startsWith("claude")) return "claude";
  if (id.startsWith("gpt") || /^o\d/.test(id) || id.includes("codex")) return "codex";
  if (id.startsWith("gemini")) return "gemini";
  return null;
}

/** The model a turn ended on, for spotting switches between turns. */
export function lastModel(models: readonly string[]): string | undefined {
  return models[models.length - 1];
}

/** Model ids a person would recognise: tools log placeholders such as "<synthetic>" for their own notices. */
export function realModels(models: readonly string[]): string[] {
  return models.filter((m) => m && !m.startsWith("<"));
}

/** "Opus 5.5, GPT-5.5 Codex": distinct labels for a list of model ids. */
export function modelList(models: readonly string[]): string {
  return [...new Set(realModels(models).map(modelLabel))].join(", ");
}
