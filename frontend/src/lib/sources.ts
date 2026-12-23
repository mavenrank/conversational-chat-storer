import type { SourceId } from "./types";

/** Display name and brand colour (a Tailwind text class) for each tool. */
export const SOURCE_STYLE: Record<SourceId, { label: string; text: string }> =
  {
    claude: { label: "Claude", text: "text-claude" },
    opencode: { label: "OpenCode", text: "text-opencode" },
    gemini: { label: "Gemini", text: "text-gemini" },
    kilocode: { label: "Kilocode", text: "text-kilocode" },
    codex: { label: "Codex", text: "text-codex" },
  };

/** What started a chat, as the tool records it, in words. */
const CLIENTS: Record<string, string> = {
  "t3-code": "T3 Code",
  "T3 Code": "T3 Code",
  t3code_desktop: "T3 Code",
  "claude-desktop": "Claude Desktop",
  cli: "Claude Code CLI",
  "sdk-cli": "claude -p",
  "sdk-ts": "Agent SDK",
  "sdk-py": "Agent SDK",
  "Codex Desktop": "Codex Desktop",
  codex_work_desktop: "Codex Desktop",
  "codex-tui": "Codex CLI",
  codex_exec: "codex exec",
  cadence_tutor: "Cadence",
};

export function clientLabel(client: string): string {
  return CLIENTS[client] ?? client;
}
