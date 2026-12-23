# CCS hub plan: design, chat view, agent graph, stack

Status: proposal, December 23, 2026. Nothing here is built yet.
Scope: turn CCS from a history viewer into the hub that keeps and shows every
agent chat on every machine, with the fluid feel of T3 Code.

The one-line version: **move turn grouping and paging to the server, read T3
Code's own state database for the agent graph, put every view behind a URL,
and render chats with a bottom-anchored virtual list (the same list T3 Code
uses).** Everything else follows from those four.

---

## 0. What the data says (measured today)

These numbers drive the plan. They come from the running API and from local
files, read only.

| Fact | Value | Consequence |
|---|---|---|
| Largest local Claude chat (`9963dd75`) | 9,153 records, 320 prompts, **9.7 MB** JSON, 1.2–1.3 s server time warm | The chat must be paged. Today it is sent whole on every change. |
| Responses are not compressed | 200 listing rows = 246 KB with or without `Accept-Encoding: gzip` | Add compression first. It is a one-line win. |
| Listing row size | about 1.2 KB a row; 1,009 chats on 4 machines | Full listing is about 1.2 MB raw. Send changes, not the whole list. |
| `9d8334e1` (Grove, T3 Code) | 2,095 records; 124 "user" messages, of which **43 are `<task-notification>`** and 1 carries `[Thread: …; ref=…]` context | A turn cannot be "everything between two user records". Injected messages must be classified. |
| Same chat, records between real prompts | average 16, max 193 | One reply really is up to 193 rows today. This is the "WORK 1, WORK 1, WORK 1" problem. |
| Same chat, tool mix | Bash 503, Agent 94, preview_* 108, delegate_task 36, Read 54, Write 49, Edit 37, PowerShell 51 | Tool summaries must cover shell, files, subagents, T3 delegation and browser tools well. The long tail can be generic. |
| Same chat, payload bytes | command output 0.8 MB, text 0.5 MB, thinking 0.3 MB, generic 0.23 MB | Eliding big payloads stays. Paging by turn removes most of the rest. |
| Claude records | user records carry `origin.kind = "task-notification"`; `derived-from` records exist; 101 tool calls with `run_in_background` in one chat; `entrypoint: "t3-code"` | Background work and notifications are detectable from the transcript alone. |
| T3 Code state DB | `~/.t3/userdata/statev2.sqlite`, 827 MB + 107 MB WAL. Small projection tables: threads 412, provider threads 191, subagents 287, context transfers 185 | The full cross-tool agent graph exists locally. Only small tables need reading. |
| T3 → native id mapping | `orchestration_v2_projection_provider_threads.payload_json.nativeThreadRef.nativeId` equals the Claude session UUID or Codex thread id (checked against this very chat: `0c019c1f-…`) | CCS can join T3 threads to its own chats exactly, not by guessing. |
| T3 lineage | `projection_threads.payload_json.lineage` = `{parentThreadId, relationshipToParent: subagent \| fork, rootThreadId}`; 230 subagent, 5 fork | Delegations (`delegate_task`) and forks across Claude and Codex are recorded as parent links. |
| T3 subagents table | `origin`: `app_owned` 142 (delegate_task), `provider_native` 145 (Claude Agent, Codex spawn) | Both kinds of child are listed with status, model, prompt and result. |
| CSS `zoom: 1.3` on `<html>` | 90 `[Npx]` literals in components; Radix wrappers cancel the zoom | This is what blocked JS virtualization. Replace it with rem scaling (phase 1). |

---

## 1. Information architecture

### 1.1 Shell

One layout everywhere, modelled on T3 Code's `AppSidebarLayout.tsx` +
`Sidebar.tsx` + `RightPanelTabs.tsx`:

```
┌──────────────┬──────────────────────────────────────────────┬───────────────┐
│ Sidebar      │ Tab strip (in-app tabs, chats only)          │ Right panel   │
│  ⌘K Search   ├──────────────────────────────────────────────┤ (per page)    │
│  Overview    │                                              │  Agents       │
│  Projects    │                                              │  Outline      │
│  Agents      │            main view (route)                 │  Details      │
│  Machines    │                                              │  Links        │
│  Spending    │                                              │               │
│  ─────────   │                                              │               │
│  Live now    │                                              │               │
│  Projects ▾  │                                              │               │
│   chats…     │                                              │               │
│  Settings ⚙  │                                              │               │
└──────────────┴──────────────────────────────────────────────┴───────────────┘
```

- **Sidebar**: nav links at the top, then a **Live now** group (chats running
  or waiting, any machine), then history grouped by project (T3 Code groups
  threads under projects; do the same, with "Other" for chats without a cwd).
  Flat "latest first" stays available as a toggle. Filters (project, source,
  machine, client, automated) move into one filter menu at the top of the
  list. Projects are **Delta's projects** when Delta is reachable (section
  4.4), so one project spans every checkout on every laptop; without Delta
  they fall back to the cwd folder name, as today.
- **Tab strip**: only above chat views. Pages such as Overview are not tabs.
- **Right panel**: collapsible, remembers width and open tab per page type.
  On a chat it shows Agents, Outline (the turn list), Details (models, cwd,
  tokens, cost, files touched) and Links (back-links and references).
- **Command palette** (`Ctrl+K`), like T3 Code's `CommandPalette.tsx`: jump to
  chat by title, project, machine; run actions (Backup now, Toggle theme,
  Open in T3 Code, Copy link). It is also the quick search.

### 1.2 Pages and routes

Use real URLs for everything (TanStack Router, file routes like T3 Code's
`apps/web/src/routes/_chat.*.tsx`).

| Route | Page | Main content | Right panel |
|---|---|---|---|
| `/` | Overview | Live now, today, KPIs, activity heatmap, recent chats | none |
| `/chat/$chatId` | Chat | turn timeline | Agents · Outline · Details · Links |
| `/chat/$chatId?turn=42` | Chat at turn 42 | scrolls to and highlights the turn | same |
| `/chat/$chatId?step=42.7` | Chat at a step | opens that step | same |
| `/chat/$chatId?split=$childId` | Chat with a child beside it | split view | same |
| `/agents` | Agent runs | roots with children, swimlane timeline | filters |
| `/agents/$chatId` | One run tree | full tree + swimlanes for one root | selected node |
| `/projects` | Projects | one row per Delta project: chats, prompts, last activity, running now, machines, branch/dirty badge | filters |
| `/projects/$projectId` | One project | per-project stats (activity over time, by tool, model, machine, cost), its chats, its agent runs, link to Delta | Delta checkout details |
| `/machines` | Machines | one card per device | none |
| `/machines/$name` | One machine | sources, poll, backup coverage, errors | none |
| `/search?q=&source=&device=&from=&to=` | Search | ranked hits with excerpts, grouped by chat | filters |
| `/stats` | Statistics | charts by tool, model, machine, client, project | range picker |
| `/spend` | Accounts and spending | subscriptions ledger, paid vs API value | none |
| `/settings/{general,sources,machines,appearance,data}` | Settings | forms | none |

`$chatId` is the existing global id, `encodeURIComponent`-encoded:
`claude:<uuid>`, `codex:<uuid>`, `@friday-mba/claude:<uuid>`. Old
`localStorage` tabs migrate to these routes on first load.

**`/chat/<encodeURIComponent(id)>` is a committed, stable deep link** (Delta
links to it). It must keep working forever: future view options go in search
parameters, never in the path, and the backend on port 8787 serves the built
app (or redirects to it) for `/chat/*`, so the link works when the Vite dev
server is not running. Every list filter, including `project`, is also a search
parameter (`/?project=grove&device=friday-mba`), so filtered views are links.

### 1.3 In-app tabs and browser tabs

Both, because every view has a URL.

- **Click** on a chat: opens it in the current in-app tab (preview tab, italic,
  as today). **Double-click** or any interaction inside it pins it.
- **Ctrl/Cmd+click, middle-click**: a real browser tab. It paints from the
  IndexedDB cache (section 5.4) before the network answers.
- **Shift+click** or "Open beside": split view (`?split=`), replacing today's
  subagent pane with a general one.
- The tab strip is a view of router state: each in-app tab stores its own last
  URL (including `?turn=`), so switching tabs restores the exact place.
- Keep the last 3 tabs mounted with React 19's `<Activity mode="hidden">`, so
  switching back is instant and keeps scroll and expanded steps. Older tabs
  unmount and restore from their URL.
- Closed tabs: `Ctrl+Shift+T` reopens (T3 Code: `ReopenClosedViewShortcut.tsx`,
  `closedViewStore.ts`).

---

## 2. Design language

### 2.1 Principles

1. **Quiet by default.** Neutral surfaces, one accent, colour only for meaning
   (status, diff, errors, brand logos at icon size). No coloured rails or strips
   on messages, rows or cards.
2. **The answer is the content; the work is metadata.** Work collapses into one
   line per turn; it never pushes the answer off screen.
3. **Nothing jumps.** Reserve space for counts and costs, keep row heights
   fixed in lists, animate height changes, keep the scroll anchor when content
   loads above.
4. **Everything is a link.** Chats, turns, steps, files, machines, models and
   agents all have URLs or open a filtered view.

### 2.2 What to take from T3 Code (with sources)

All paths are in `pingdotgg/t3code` under `apps/web/src/`.

| Take | From | How CCS uses it |
|---|---|---|
| Bottom-anchored virtual list | `components/chat/MessagesTimeline.tsx` (`LegendList` with `initialScrollAtEnd`, `maintainScrollAtEnd`, `maintainVisibleContentPosition`, `estimatedItemSize={90}`, `getItemType`) | Same list and props for the chat view. Turns are rows. |
| Following the live end | `components/chat/useTimelineFollow.ts`, `timelineScrollAnchoring.ts` | Stick to the bottom while a chat runs unless the reader scrolled up; then show a "N new steps ↓" pill. |
| Restoring position per thread | `useTimelinePositionRestore.ts`, `lib/preserveReadingPosition.ts` | Per-tab scroll restore keyed by chat id + turn. |
| Turn minimap | `components/chat/TimelineMinimap.tsx`, `timelineMinimapItems.ts` | A thin rail of prompt ticks on the right edge; hover shows the prompt, click jumps (and loads that page). |
| Work rows | `TimelineWorkGroupRows.tsx`, `TimelineWorkEntryRow.tsx`, `WorkLog.tsx`, `TimelineToolActivityIcon.tsx` | One row per step, icon + verb + object + outcome, expands in place. |
| Elapsed timers | `components/chat/AgentElapsed.tsx`, `TimelineWorkGroupRows.logic.ts` (`formatWorkingTimerNow`) | "Working 1m 12s" on running turns, one shared ticking clock. |
| Background work | `components/chat/BackgroundWorkDetails.tsx` (sections for branches and pending subagents) | The "Waiting on" popover on a running turn. |
| Subagents panel | `components/chat/ThreadSubagentsPanel.tsx`, `ProviderSubagentBar.tsx`, `SubagentTooltipContent.tsx` | "Agents in this chat" right-panel tab. |
| User message rows | `TimelineUserMessageRow.tsx` | Right-aligned plain bubble, attachments as chips. |
| Status in lists | `ThreadStatusIndicators.tsx`, `ConnectionStatusDot.tsx` | Sidebar row status dot and machine dots. |
| Stable derived rows | `hooks/useIncrementalTimelineEntries.ts`, `useTimelineRows.ts` (identity-preserving projections) | Turn rows keep object identity across refetches so memoized rows skip render. |
| Command palette | `CommandPalette*.tsx` | `Ctrl+K`. |
| Animated height | `AnimatedHeight.tsx` | Step expand and collapse. |
| Routing | `routes/_chat.$environmentId.$threadId.tsx` | `/chat/$chatId`. |
| Read-only timeline | `components/chat/ReadOnlyThreadTimeline.tsx` | Closest analogue to what CCS shows: no composer. |
| Hover cards for threads | `ThreadHoverCard.tsx`, `ThreadChipHoverCard.tsx` | Hovering a linked chat shows title, status, last answer; also triggers prefetch. |

Do **not** copy: the composer, terminals, git and PR controls, Effect runtime,
Base UI migration, i18n via gt-react. CCS is read-only and single-user.

### 2.3 Tokens

Define tokens on `:root` in rem so the 1.3x base scale is a single variable:

```css
html { font-size: calc(100% * var(--ui-scale, 1.3)); }  /* replaces zoom: 1.3 */
```

| Token | Value (before scale) | Use |
|---|---|---|
| Font | Inter Variable (T3 Code uses `@fontsource-variable/inter`), `font-feature-settings: "cv11", "ss01"`; tabular numbers on all figures | UI and prose |
| Mono | Geist Mono or JetBrains Mono | code, commands, paths |
| Sizes | 11 / 12 / 13 / 14 / 16 / 20 px as `rem` steps (`--text-2xs … --text-xl`) | 13 for UI, 14 for prose, 12 for metadata, 11 for footers |
| Line height | 1.55 prose, 1.35 UI | |
| Measure | prose max 72ch; timeline max 46rem | |
| Spacing | 4 px grid; row heights 28 (step), 32 (list row compact), 52 (two-line history row) | |
| Radius | 6 (controls), 10 (bubbles, cards) | |
| Surfaces | `--bg`, `--bg-raised` (+1 step), `--bg-sunken` (code), `--border` (hairline 1px, 8–10% contrast) | |
| Accent | one blue-violet for focus, links and "working" | |
| Status | working = accent, waiting on you = amber, waiting on background = muted accent, error = red, done = muted | dots and chips only |
| Diff | green / red at 12% fill, text at full | |
| Lab colours | brand colours only on 14–16 px logos | never as fills or borders |

Dark is the default. Light gets the same tokens. All 90 `[Npx]` literals
become tokens during phase 1.

### 2.4 Density and components

| Component | Spec |
|---|---|
| History row | 2 lines, 52 px: logo + title (1 line, ellipsis) + relative time; second line: project · machine · status chip · prompts count. Selected = raised surface, no rail. |
| Live row | 1 line, 32 px: status dot + title + elapsed. |
| Step row | 28 px: 16 px icon, verb (medium), object (mono where it is code), outcome right-aligned (muted), chevron on hover. |
| Card (delegation, plan, question) | raised surface, 10 px radius, 12 px padding, no coloured border. |
| Chip | 20 px, text-2xs, border only. Used sparingly: status, client, machine. |
| Popover / hover card | 320 px max, Radix with no zoom hacks after phase 1. |
| Empty and error states | one sentence + one action, centred in the pane. |

### 2.5 Motion

- Expand and collapse: height + opacity, 160 ms, `cubic-bezier(0.32, 0.72, 0, 1)`
  (T3 Code's `--ease-drawer`).
- New steps on a live turn: fade in 120 ms, no slide.
- Status dot: one 1.6 s pulse for "working", nothing for other states.
- No animation on scroll or on rows entering the viewport.
- `prefers-reduced-motion`: all durations 0 (T3 Code does this in `index.css`).
- Pause all timers and spinners when the page is hidden (already done via
  `data-ccs-paused`; keep).

---

## 3. The chat view

### 3.1 Anatomy

```
                                  ┌─────────────────────────────┐
                                  │ Make the slider snap to 5s  │   user bubble, right
                                  └─────────────────────────────┘
  ⌄ Worked for 4m 12s · 3 thoughts · 9 tools · 1 agent · 1 wait     summary row
     ◦ Thought for 6s  "Where is snapping handled"
     ▤ Read Slider.tsx · 212 lines
     ▤ Read 3 files                                            ›
     ⌕ Searched "snapTo" in src · 4 matches
     ✎ Edited Slider.tsx                              +24 −6   ›
     ▶ Ran bun test                                16 passed   ›
     ⑂ Delegated to Codex · gpt-6-luna · xhigh       done 2m   ›
        "Review the snapping change"  →  "LGTM, one nit: …"
     ⧗ Waited 1m 40s on background task "bun build"
     ▶ Ran bun build                                      ok    ›

  The slider now snaps to 5-second steps. I changed `Slider.tsx` …   answer (prose)

  claude-opus-5-5 · 18.2k out · ≈ $0.41 · T3 Code · 13:04          quiet footer
```

- **User message**: right-aligned bubble on `--bg-raised`, max 80% width, no
  label, no rail. Attachments, images and `[Thread: …]` context render as chips
  above the text. Long prompts clamp at 12 lines with "Show all".
- **Summary row**: "Worked for {duration} · {n} thoughts · {n} tools · {n}
  agents · {n} waits". Parts with zero are left out. Closed by default for
  finished turns, open and following for the running turn.
- **Step timeline**: section 3.3.
- **Answer**: the assistant text after the last step (rules in 3.2), full
  Markdown.
- **Footer**: model(s), output tokens (tooltip with the input/cached/thinking
  breakdown, as today), cost, client, time. Copy actions appear on hover.

### 3.2 Turn grouping rules

Do this **on the server** (`ccsweb/turns.py`), one implementation shared by the
chat view, Markdown export, search indexing and the archive. Each source adapter
already yields ordered `Message`s; turn grouping runs over them.

A turn starts at a **real prompt** and runs to the next real prompt.

| Record | Classification | Becomes |
|---|---|---|
| User text typed by a person | real prompt | new turn |
| Claude user record with `origin.kind == "task-notification"`, or text starting `<task-notification>` | injected | step: "Background task finished: {summary}" linked to the call it reports (via `<tool-use-id>`) |
| Claude user record that only carries `tool_result` | injected | merged into its tool step (already done) |
| `<system-reminder>`, `<local-command-stdout>`, "Caveat: …", hook output (`system/stop_hook_summary`) | injected | hidden; shown under "Show system messages" |
| Slash command (`<command-name>`) | real prompt | turn with a command chip as the prompt |
| Compaction summary (Claude `isCompactSummary`, Codex compaction) | divider | full-width "Context compacted" divider row |
| T3 context prefix `[Thread: title; ref=thread_…]` | part of the prompt | link chips on the bubble; removed from the text |
| Codex `turn_context` / `task_started` … `task_complete` | native boundary | use Codex's own turn ids when present |
| OpenCode `step-start` / `step-finish` parts | steps within a message | steps |
| Kilo `say`/`ask` | ask = prompt or question card | |
| Text arriving while a turn runs (queued, steered) | real prompt | new turn, marked "sent while working" |

Inside a turn:

- **Steps** = thinking blocks, tool calls, injected events, and interim text.
- **Answer** = all text blocks after the last tool call or event. If the turn
  ended on a tool call (interrupted), the answer is empty and the summary row
  says "Stopped" or "Interrupted".
- **Interim text** (text between tool calls) appears in the timeline as a
  "narration" step: one line of muted prose, clamped, expands in place.
  It is never thrown away and is part of copy and export.
- **Duration** = last record time − prompt time. Step duration comes from the
  tool's own `duration_ms` when the source records it, else the gap between the
  tool call record and its result record (Claude records both with timestamps;
  today `duration_ms` is null for Claude).

### 3.3 Step summaries per tool

One table in `frontend/src/lib/steps.ts` (pure, unit tested), driven by the
existing typed `ToolDetail` categories plus tool names. Verbs are past tense for
finished steps and present for running ones ("Running bun test").

| Tool(s) | Row text | Outcome (right) | Expanded |
|---|---|---|---|
| Read, `file_read`, Codex read actions | Read `{basename}` · {lines} | lines range | content (lazy), with path |
| Write, `file_write` | Created `{basename}` · {n} lines | | content |
| Edit, MultiEdit, apply_patch, `file_edit`, Codex diffs | Edited `{basename}` | `+a −d` | diff (unified; split on wide panes) |
| Several edits to one file in a turn | Edited `{basename}` ×3 | summed `+a −d` | each diff |
| Bash, PowerShell, exec_command, shell | Ran `{command, first line, 60 chars}` | test summary if detected ("16 passed", "2 failed"), else exit code when non-zero, else duration | command + output (lazy), copy |
| Bash with `run_in_background` | Started `{command}` in background | "finished 3m later" once its notification arrives | output file link, notification |
| BashOutput, TaskOutput, `t3_background_wait` | Waited {duration} on {task title} | result | the wait's input and result |
| TaskStop, KillShell | Stopped background task {id/title} | | |
| Grep, Glob, `search` (local) | Searched "{pattern}" in {path} | {n} matches | output |
| WebSearch, web_search, tinysearch | Searched the web: "{query}" | {n} results | results |
| WebFetch, fetch | Fetched {domain} | status | text |
| ToolSearch | hidden (shown with "Show system steps") | | |
| TodoWrite, update_plan | Plan card (latest state of the list, ticked items) | {done}/{total} | history of changes |
| ExitPlanMode, proposed plans | Plan card with the plan Markdown | | |
| AskUserQuestion, request_user_input | Question card: question + options, chosen answer highlighted | answered / unanswered | |
| Agent, Task (`subagent`), Codex Spawn agent | Delegation card (3.5) | status · duration | prompt, result, link to child chat |
| `delegate_task` | Delegation card with provider logo, model, effort | status | prompt, result, child link (via T3 DB) |
| `t3_thread_send`, SendMessage | Messaged {thread or agent title} | | message text |
| `t3_thread_read`, `t3_thread_wait` | Read thread {title} / Waited on {title} | | |
| Codex Wait for agents / Message agent / Close agent | Waited on {n} agents / Messaged agent / Closed agent | | |
| `preview_*`, browser tools (consecutive) | Used the browser: opened {host}, {n} snapshots, {n} actions | | each call |
| `html_render`, `html_preview` | Rendered HTML preview | | sandboxed preview (3.8) |
| Skill | Used skill {name} | | |
| View image, image reads | Viewed `{basename}` | | thumbnail |
| MCP (`mcp__server__tool`) other | {Server} · {tool} {first key arg} | ok / error | input JSON + output |
| Thinking | Thought for {s}s "{subject}" | | thinking text (lazy) |
| Anything else | {tool name} {first short string arg} | | input + output |

Grouping inside the timeline: **3 or more consecutive steps of the same kind**
fold into one row ("Read 5 files", "Ran 4 commands · 1 failed") that expands
into the individual rows. Errors are never folded away: a failed step stays its
own row with the red outcome.

### 3.4 T3-aware states

Computed per chat on the server and sent in the summary (`activity` field,
section 5.6). Sources, best first:

1. **T3 Code state DB** (local chats started in T3 Code): run status, pending
   approvals and questions (`orchestration_v2_projection_runtime_requests`),
   pending background tasks (`provider_threads.payload_json.pendingBackgroundTasks`),
   running children (`projection_subagents.status`), settled and snoozed
   (`projection_threads.payload_json.settledAt`, `snoozedUntil`).
2. **The transcript** (all chats, including other machines): open tool call
   with no result; `run_in_background` calls without a matching
   task-notification; `delegate_task` without a result transfer; an
   AskUserQuestion with no answer; last stop reason; recency.

| State | Rule | Shown as |
|---|---|---|
| Working | a run is active or a tool call is open and the file changed within 60 s | accent pulsing dot, "Working 1m 12s" |
| Waiting on background | turn's last step is a wait, or open background tasks or children > 0 while the agent's own turn ended | muted dot + hourglass, "Waiting on 2 tasks" with a popover listing them (T3 Code's `BackgroundWorkDetails`) |
| Waiting on you | pending approval or question, or T3 run status awaiting input | amber dot, "Needs your answer" |
| Delegated | children running, parent idle | "2 agents working" |
| Idle | last turn ended normally | no dot |
| Settled | T3 marked it settled | no dot, dimmed in Live now |
| Stalled | was working, no file change for 10 min and no end marker | grey dot, "No activity for 12m" |

Notifications: when a chat goes from Working to Waiting on you or Idle, the
installed PWA can raise a desktop notification (opt-in, off by default).

### 3.5 Delegation cards

```
┌ ⑂  Codex · gpt-6-luna · xhigh                     ● working 2m 10s ┐
│ Draft note: number-system.power-cycles                             │
│ "Follow the brief in …/BRIEF.md exactly …"            (2 lines)    │
│ ─────────────────────────────────────────────────────────────────  │
│ Result: "I've drafted the manifest: 140 lectures …"   (3 lines)    │
│ Open ↗   Open beside ⇥   Open in T3 Code                           │
└────────────────────────────────────────────────────────────────────┘
```

- Header: target provider logo, model, effort, status, duration.
- Title from `delegate_task.title`, Agent `description`, or Codex spawn prompt.
- Prompt and result clamp to 2 and 3 lines; expand in place.
- **Open** goes to the child chat; **Open beside** opens the split; hover
  prefetches the child's outline.
- **Open in T3 Code** uses the `t3-thread://v2/{environmentId}/{threadId}` link
  T3 Code itself returns in `delegate_task` output (check the protocol handler
  is registered on Windows before shipping the button).
- When the child is on another machine or not yet indexed, the card still shows
  everything the parent recorded, with "child not found" instead of Open.

### 3.6 Opening at the bottom, loading upward, keeping turn 1

1. `GET /api/sessions/{id}/outline` returns every turn's header (prompt preview,
   counts, duration, status, tokens): about 200 bytes a turn, 64 KB for the
   320-prompt chat.
2. In parallel: `GET …/turns?last=8` (the newest turns) and `GET …/turns?range=0`
   (turn 0). The list renders the outline as **placeholder rows with real
   heights estimated from the outline** (prompt length + collapsed summary
   height), so the scrollbar is honest from the first paint.
3. LegendList opens with `initialScrollAtEnd`. Turn 0 sits in
   `ListHeaderComponent`, so scrolling to the very top always shows the first
   prompt and answer, loaded.
4. `onStartReached` (and the minimap) fetches older pages of 16 turns through
   `useInfiniteQuery` with `maxPages` unset (pages are small and cached).
   `maintainVisibleContentPosition` keeps the reader's place while a page lands.
5. Jumping to turn N (minimap, search hit, `?turn=`) fetches the page that
   contains N and scrolls there; neighbours load as the user scrolls.
6. Running chats: the live tail (5.5) appends steps to the last page;
   `maintainScrollAtEnd` follows only when the reader is within 1 row of the end.

### 3.7 Long chats

- Rows are turns, not records: 320 rows for the largest chat instead of 9,153.
- A turn with 193 steps renders its timeline collapsed; expanded, steps beyond
  the first 40 render in chunks of 40 ("Show 153 more steps").
- Step payloads stay lazy (`/blocks/{m}.{b}` as today).
- Markdown parses once per block text (memo keyed by a hash) and code
  highlighting runs in a worker (Shiki, loaded only when a code block is on
  screen; T3 Code does the same in `lib/incrementalHighlighting.ts`).
- Find in chat (`Ctrl+F` inside the view, like T3 Code's `FindBar.tsx`): uses
  the server search index restricted to the chat, then jumps to the turn.

### 3.8 Embedded HTML

Keep today's rule (source by default, preview on request) and make preview
stronger, because a new browser tab must stay sandboxed too:

- Preview renders in `<iframe sandbox="" srcdoc>` (no `allow-scripts`, no
  `allow-same-origin`, no forms, no popups), plus the existing CSP meta.
- "Open in new tab" goes to a new endpoint,
  `GET /api/sessions/{id}/blocks/{ref}/html`, served with
  `Content-Security-Policy: sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:`
  and `X-Content-Type-Options: nosniff`. The CSP `sandbox` directive gives the
  page an opaque origin even when opened directly, so it cannot read CCS's API.
- Never use `blob:` URLs for agent HTML: they inherit CCS's origin.
- Markdown links stay limited to http(s) and mailto; images to https and data.

### 3.9 Copy and export

| Action | Where | Content |
|---|---|---|
| Copy prompt | user bubble hover | prompt text |
| Copy answer | footer hover | answer Markdown |
| Copy turn | summary row hover | prompt + steps (one line each) + answer |
| Copy step | step hover | command / diff / content |
| Copy link | turn and step hover | `/chat/{id}?turn=n` (or `step=`) |
| Copy chat as Markdown | chat header | as today |
| Export | chat header menu | Markdown, JSON (CCS schema, same as the archive), standalone HTML (static, no scripts) |
| Export selection | turn multi-select (Shift+click turn headers) | Markdown of the chosen turns |
| Copy reference for an agent | chat header menu | path to the archived Markdown file in `~/.ccsweb/archive` plus title, so another agent can read it |

---

## 4. Agent relationships

### 4.1 What exists per source

| Source | Relationship | Where it is recorded | CCS today |
|---|---|---|---|
| Claude Code | Subagent (Agent/Task tool) | `<session>/subagents/agent-*.jsonl` + `.meta.json` `toolUseId`; `isSidechain` | linked and shown |
| Claude Code | Background tasks | `run_in_background` in tool input; `<task-notification>` user records with `origin.kind`, `<task-id>`, `<tool-use-id>`, `<status>`, `<summary>`, `<result>` | rendered as user messages (wrong) |
| Claude Code | Messages to agents | `SendMessage` tool (`to`, `recipient_kind`) | generic tool |
| Claude Code | Resume / fork | `derived-from` records; `parentUuid` chains | not read |
| Claude Code | Started from | `entrypoint` (`t3-code`, `cli`, `sdk-cli`, …) | read (`client`) |
| Codex | Spawned agents | `collabAgentToolCall` `spawnAgent` with `receiverThreadIds`; thread `source` subagent metadata | linked and shown |
| Codex | Waits, messages, close | `collabAgentToolCall` `wait`, `sendInput`, `closeAgent` | generic rows |
| Codex | Forks | `forked_from_id` | read |
| Codex | Approval reviews | Guardian threads | read, hidden by default |
| Codex | Started from | `originator` (`T3 Code`, `t3code_desktop`, `codex_exec`, `cadence_tutor`) | read |
| Codex | Automation | Cadence runtime dirs | read (`automation`) |
| OpenCode | Subagents | `session.parent_id`, `task_id:` in task output | linked |
| T3 Code | Thread → native chat | `statev2.sqlite` `orchestration_v2_projection_provider_threads.payload_json.nativeThreadRef.nativeId` | **not read** |
| T3 Code | Delegation, subagent, fork | `orchestration_v2_projection_threads.payload_json.lineage` (`parentThreadId`, `relationshipToParent`, `rootThreadId`) | **not read** |
| T3 Code | Child runs with status | `orchestration_v2_projection_subagents` (`origin` app_owned / provider_native, status, model, prompt, result, timestamps) | **not read** |
| T3 Code | Context moves | `orchestration_v2_projection_context_transfers` (`subagent_spawn`, `subagent_result`, `provider_handoff`, `fork`) | **not read** |
| T3 Code | Messages between threads | `t3_thread_send` input `threadId`; `[Thread: …; ref=thread_…]` prompt prefixes; `t3-thread://` links in text | generic / plain text |
| T3 Code | Scheduled runs | `scheduled_tasks` (`thread_id`) | **not read** |

### 4.2 New parsing

1. **`sources/t3state.py`** (new; an enricher, not a chat source). Reads only
   the small projection tables listed above, read-only (`mode=ro`, WAL
   honoured, 2 s busy timeout, short-lived connection, as `codex_index.py` does).
   Re-reads when the WAL file's size or mtime changes, at most every 5 s.
   Never touches `turn_items`, `messages`, search tables or any `auth_*`,
   `secrets`, `peer_environment_links` data. Gate on the
   `effect_sql_migrations` max id and on column presence; if the schema is not
   recognised, log once and disable the enricher (CCS keeps working without it).
   Output: `t3_threads(thread_id → native chat id, title, project, state,
   lineage)` and edges.
2. **Edges table** in `~/.ccsweb/index.sqlite`:

   ```sql
   CREATE TABLE links (
     src TEXT NOT NULL,          -- CCS chat id (parent / sender / referrer)
     dst TEXT NOT NULL,          -- CCS chat id, or 't3:<thread_id>' until resolved
     kind TEXT NOT NULL,         -- subagent | spawn | delegate | message | fork | handoff
                                 -- | background | automation | mention | review
     via TEXT,                   -- tool call id or record id that created it
     at TEXT,                    -- ISO time
     meta TEXT,                  -- JSON: model, effort, title, status
     PRIMARY KEY (src, dst, kind, via)
   );
   CREATE INDEX links_dst ON links(dst);
   ```

   Every adapter writes its own edges during indexing (Claude subagents and
   SendMessage, Codex spawns and forks, OpenCode parents); the T3 enricher adds
   `delegate`, `fork`, `handoff` and resolves `t3:` ids. Mentions come from a
   cheap scan of prompts for `ref=thread_…`, `t3-thread://` and CCS URLs.
3. **Background tasks**: the Claude adapter pairs each `run_in_background`
   call with its task-notification by `tool-use-id`, giving
   `started_at/finished_at/status/summary` for the step and for the activity
   state. Codex: pair `spawnAgent` with `wait` results.
4. **Automation roots**: chats with `is_automated` get an `automation` edge
   from a virtual node `auto:<automation name>` ("Cadence comparison"), so the
   Agents page can show each automation as a lane.
5. **Peers**: edges are computed by the hub from transcripts it already
   fetches, so peers (including Friday MBP) get no extra requests. The T3
   enricher runs on each machine that has T3 Code; peers that run a newer
   `ccsweb` expose `GET /api/links?since=` and the hub reads it on the peer's
   existing poll, in the same request budget.

### 4.3 How to show it

| Place | View |
|---|---|
| Chat, right panel "Agents" | Indented tree of this chat's whole family: root at top (even if you opened a child), children with provider logo, model, title, status, duration. Current chat highlighted. Click opens, Shift+click opens beside. Counts per level ("12 agents, 3 running"). |
| Chat, step timeline | Delegation cards (3.5) in place, at the moment they happened. |
| Chat, header | Breadcrumb when the chat is a child: `Grove plan › Draft note: power-cycles`. |
| Chat, right panel "Links" | Back-links: "Referenced by" (mentions, messages from other threads) and "Forked into". |
| `/agents` | One row per root run with its tree collapsed, filters by provider, model, machine, automation. Toggle to **swimlanes**: time on x, one lane per agent, bars for active time, dots for messages and waits. This shows parallel fan-out (the Grove plan launched 94 subagents and 36 delegations) far better than a node graph. |
| `/agents/$chatId` | The swimlanes for one family, full width, with the tree on the left as lane labels. |
| Overview | "Agent activity today": runs started, delegations by target model, automation runs. |

No force-directed graph: it looks impressive and answers nothing. Trees answer
"who started what", swimlanes answer "what ran in parallel and how long".

### 4.4 Projects and Delta

Delta (`C:\Users\FrostyFjord\Repos\delta`, `localhost:8765`) knows the git
checkouts and projects on each laptop, plus T3 projects. CCS links to it read
only; neither app writes to the other.

**CCS reads Delta.** `GET http://127.0.0.1:8765/api/projects` (Delta's
`bridge.export()`, schema 1, strong ETag) returns
`{machine, normalise, projects: [{id, name, status, url, flags, roots: [{machine,
path, norm, git, branch, dirty, ahead, behind, unpushed, t3_project, private}]}]}`.

- Fetch on start, then every 60 s with `If-None-Match` (a 304 costs nothing).
  Cache the last answer in `~/.ccsweb/delta-projects.json` so projects show
  when Delta is closed. Delta deliberately does not count `/api/projects`
  reads as window activity, so polling it does not keep Delta's server alive.
- **Matching**: normalise each chat's cwd with Delta's rule, mirrored exactly
  (`bridge.norm`: backslashes to `/`, trailing `/` dropped, casefold when the
  path has a drive letter or UNC prefix). Match on the chat's machine (local
  device name or `device`, lowercased) against `roots[].machine`, longest
  `norm` prefix wins, and the prefix must end at a path separator. A chat
  matches at most one project. Keep both sides' rule in one tested function
  with shared fixtures, since Delta's docstring says the two must stay in step.
- Store the match in the index (`project_id`, `project_root`) and recompute
  only when Delta's ETag changes or a chat's cwd changes.
- T3 Code chats whose cwd is a worktree (`~/.t3/worktrees/…`) match through
  Delta's `t3_project` field and the T3 enricher's project id, not the path.
- `private` roots: CCS shows them locally but never includes their titles in
  what it serves to other machines.

**CCS shows it.**

| Place | View |
|---|---|
| Chat header | project badge: Delta project name · branch · `3 dirty` / `2 unpushed` when non-zero; click opens the project's Delta `url`; hover shows the checkout path and machine |
| Sidebar | project grouping and the project filter use Delta projects |
| `/projects`, `/projects/$projectId` | per-project stats (1.2) from `timeseries?project=` |
| Overview | "Busiest projects this week" |

**Delta reads CCS.** Delta's `bridge.Chats` already calls
`GET {ccs}/api/activity/by-project` every 30 s with `If-None-Match` and a 2 s
timeout, and reads `projects[<delta id>].{chat_count, automated_count,
last_chat_at, machines, recent[].title, recent[].url}` plus `generated` and
`unmatched_count`. CCS implements exactly that, and adds fields Delta can
adopt later:

```jsonc
// GET /api/activity/by-project      ETag = index version + Delta ETag
{
  "app": "ccs", "schema": 1, "generated": "2026-12-23T13:05:00Z",
  "unmatched_count": 41,                       // chats with a cwd that matched no project
  "projects": {
    "<delta project id>": {
      "chat_count": 57, "automated_count": 6, "last_chat_at": "…",
      "machines": ["fjora", "friday-mba"],
      "running_count": 1, "waiting_count": 0,  // from activity states (3.4)
      "prompts_7d": 84, "output_tokens_7d": 412000, "api_value_30d_usd": 31.2,
      "recent": [{ "id": "claude:…", "title": "…", "at": "…", "state": "idle",
                   "url": "http://127.0.0.1:8787/chat/claude%3A…" }]   // ≤ 5
    }
  }
}

// GET /api/activity/by-folder?machine=fjora&path=C:/Users/…/Repos/grove
// Same per-project shape for one normalised folder prefix, for Delta's
// checkout and folder views, including folders Delta has not filed under a project.
```

`recent[].url` is always the committed `/chat/<encodeURIComponent(id)>` form on
the CCS origin. Both endpoints are built once per index version and served as
bytes with ETags, like `/api/sessions`, so Delta's 30 s polling costs a 304.

---

## 5. Stack and performance

### 5.1 Verdict on the current stack

- **Keep** React, Vite, Tailwind v4, Radix, TanStack Query, FastAPI, sqlite.
  They are the right tools; the slowness comes from data shape (whole chats,
  records as rows, no compression, no paging), not from the libraries.
- **TanStack Query is good for this.** It is what T3 Code would use if it were
  read-only. What to get from it is in 5.3.
- **No desktop wrapper now.** Make the app an installable PWA. Revisit Tauri
  only if tray icons or OS-level shortcuts become important.

### 5.2 Libraries

Pin exact versions at install time. Versions marked (T3) are the ones T3 Code
pins today and are known to work together.

| Need | Choice | Version | Why |
|---|---|---|---|
| React | `react`, `react-dom` | 19.3.x (T3) | `<Activity>` for kept-alive tabs, better transitions, `useEffectEvent` |
| Routing | `@tanstack/react-router` + `@tanstack/router-plugin` | ^1.160 (T3) | typed search params (`turn`, `split`, filters), loaders that call `ensureQueryData`, intent preloading on hover |
| Server state | `@tanstack/react-query` | latest 5.x | already in use |
| Cache persistence | `@tanstack/react-query-persist-client` + `@tanstack/query-async-storage-persister` + `idb-keyval` | same 5.x as Query; idb-keyval 6.x | instant paint on reload and in new browser tabs |
| UI state | `zustand` with `persist` | 5.0.x (T3) | tabs, panels, filters, preferences; replaces the `useState` + `localStorage` pairs in `App.tsx` |
| Virtual lists | `@legendapp/list` | 3.9.0 (T3) | chat-grade: bottom anchoring, prepend without jump, recycling; also used for the history sidebar |
| Throttle / debounce | `@tanstack/react-pacer` | ^0.19 (T3) | hover-intent prefetch, search input, live-tail batching |
| Code highlighting | `shiki` in a Web Worker | current | lazy, off the main thread |
| Diffs | keep `Diff.tsx`; consider `@pierre/diffs` (T3) later for split view and word diffs | | |
| Charts | small in-house SVG components (bar, stacked bar, heatmap, sparkline) | | four chart types, consistent with the design, no 100 KB dependency |
| PWA | `vite-plugin-pwa` | 1.x | installable window, offline shell, notifications |
| Fonts | `@fontsource-variable/inter` (T3), keep a mono | | |
| Backend compression | Starlette `GZipMiddleware` (or `brotli-asgi`) | | 5–10x smaller JSON |
| Backend JSON | keep pydantic `dump_json` (Rust) | | already fast |
| Search | sqlite FTS5 with `tokenize='trigram'` (T3 Code uses the same tokenizer) | | substring search over every chat, every machine |

Remove after migration: the zoom workarounds in `index.css` and the Radix
wrappers, `uiScale.ts`, `useStableSessionOrder` logic that the router and
store replace.

### 5.3 What more to get from TanStack Query

| Setting / API | Use |
|---|---|
| `staleTime: Infinity` on every query | SSE tells us when data changes. Today the default `staleTime: 0` refetches on every mount and window focus. |
| `refetchOnWindowFocus: false`, `refetchOnReconnect: false` | same reason; reconnect is handled by the SSE `changed: null` event |
| `networkMode: "offlineFirst"` | show cached data when the API is down (backend restarting) instead of an error |
| `queryClient.setQueryData` from SSE payloads | apply changed summaries and appended steps in place, no refetch (5.6) |
| `useInfiniteQuery` for turn pages | `getPreviousPageParam` = older turns; `initialPageParam` = last page |
| `prefetchQuery` on hover with 80 ms intent (pacer) | outline + last page of the chat under the pointer, child chat on delegation-card hover |
| Router loaders + `ensureQueryData` | data starts loading on navigation intent, before render |
| `select` | derive sidebar groups (project, live now) without copying the listing |
| `placeholderData: keepPreviousData` | filters and search keep old results until new ones land |
| `persistQueryClient` with `dehydrateOptions.shouldDehydrateQuery` | persist listings, outlines, the last 2 pages of the 20 most recent chats; skip block payloads; `maxAge` 7 days; `buster` = API schema version |
| Query key factory (exists: `lib/queries.ts`) | extend with `outline`, `turns`, `links`, `activity`, `timeseries`, `search` |
| `gcTime` 30 min for turn pages, 5 min for blocks | memory stays bounded with many tabs |

### 5.4 Local persistence and offline

- IndexedDB (via the persister) holds listings, outlines and recent pages, so a
  reload or a new browser tab paints the last state with zero requests, then
  revalidates with ETags.
- One SSE connection per browser, not per tab: the first tab takes a
  `navigator.locks` lock, opens `EventSource`, and forwards events on a
  `BroadcastChannel("ccs-events")`; other tabs listen. If the leader closes,
  another tab takes the lock.
- The archive (`~/.ccsweb/archive`) is the real offline store; the browser
  cache only makes the UI fast.

### 5.5 Live updates that arrive quickly

Today the path from an agent writing to the screen is: watcher throttle (up to
2 s per source) + SSE loop (0.5 s) + client batch (1.5 s) + full transcript
refetch (up to 1.3 s and 9.7 MB). Target: under 500 ms for the chat being read,
under 3 s for listings.

1. **Tail the open chats.** The browser sends the ids of visible chats:
   `GET /api/events?watch=<id>&watch=<id>` (reconnect when the set changes).
   The server keeps a byte offset per watched local file, parses only appended
   lines (Claude and Codex are append-only JSONL), debounces 250 ms, and sends
   `turn` events: `{chat, turn, steps_appended: [...], answer_delta?, activity}`.
   The client merges them with `setQueryData` into the last page.
2. **Send rows, not ids**, for listing changes: `index` events carry the changed
   `SessionSummary` rows (up to 50; beyond that, `changed` ids as today).
3. **Shorten the server loop** to an `asyncio.Event` set by the indexer instead
   of a 0.5 s sleep.
4. **Client batching** drops from 1.5 s to 300 ms for listing events, since
   they no longer trigger refetches.
5. **Peers keep their poll** (`poll_seconds`). Friday MBP stays exactly as
   today. Optional per-peer `"push": true` subscribes the hub to that peer's
   `/api/events` (one idle connection, cheaper than polling) for robust peers
   such as friday-mba; it defaults to off.

### 5.6 Backend API changes

| Change | Endpoint | Notes |
|---|---|---|
| Compression | all | `GZipMiddleware(minimum_size=1024)`; SSE excluded |
| Turn outline | `GET /api/sessions/{id}/outline` | `{turns: TurnHeader[], version}`; ETag |
| Turn pages | `GET /api/sessions/{id}/turns?before=N&limit=16`, `?last=8`, `?range=a-b` | elided like today; ETag per page |
| Parse cache | internal | parsed `SessionDetail` + turns cached per file stamp (LRU 8 chats) so pages are slices, not re-parses |
| Incremental tail | internal | per watched file byte offset; append-only parse |
| Live chat events | `GET /api/events?watch=…` | `turn` events as in 5.5 |
| Rows in index events | `GET /api/events` | `rows: SessionSummary[]` when ≤ 50 changed |
| Listing deltas | `GET /api/sessions?since=<version>` | `{version, rows, removed}` for clients that missed events |
| Slimmer rows | `GET /api/sessions` | drop `source_path` (move to detail), keep usage as `{out, in, cached, think, cost}` |
| Activity | in summaries | `activity: {state, since, waiting_on: [...], children_running}` (3.4) |
| Links | `GET /api/sessions/{id}/family`, `GET /api/links?since=` | tree for the Agents tab; delta feed for peers |
| T3 mapping | in summaries | `t3: {thread_id, environment_id, url}` when known |
| Sandboxed HTML | `GET /api/sessions/{id}/blocks/{ref}/html` | CSP `sandbox` header (3.8) |
| Search | `GET /api/search?q=&source=&device=&chat=&from=&to=` | FTS5 over the archive's normalised transcripts; results grouped by chat with turn numbers |
| Statistics | `GET /api/stats/timeseries?bucket=day\|week&by=source\|model\|device\|client\|project&metric=chats\|prompts\|output\|cost` | from `index.sqlite`; ETag per index version |
| Machines | `GET /api/devices` adds `version`, `sources`, `poll_seconds`, `archive_coverage`; `PUT /api/devices/{name}` edits `peers.json` (name, url, poll, push, enabled) | token values are write-only and never returned |
| Version | `GET /health` adds API schema version | used as the cache `buster` and for peer feature checks |
| Delta projects | internal reader of Delta `/api/projects`; `project_id` on summaries; `?project=` on listings, stats and search | 4.4 |
| Activity for Delta | `GET /api/activity/by-project`, `GET /api/activity/by-folder?machine=&path=` | the contract Delta already calls (4.4) |
| Stable chat links | backend serves the built app for `/chat/*` | the committed deep link |

Shapes (TypeScript, mirrored in pydantic):

```ts
interface TurnHeader {
  index: number;                 // 0-based
  prompt: string;                // first 200 chars, context chips removed
  prompt_kind: "text" | "command" | "queued" | "none";
  started_at: string | null;
  duration_ms: number | null;
  counts: { thoughts: number; tools: number; agents: number; waits: number; errors: number };
  status: "done" | "running" | "interrupted" | "error";
  output_tokens: number;
  cost_usd: number | null;
  est_height: number;            // collapsed row height hint in rem
}

interface Turn extends TurnHeader {
  prompt_blocks: Block[];
  context: { kind: "thread" | "file" | "image"; title: string; ref: string }[];
  steps: Step[];
  answer: Block[];
  models: string[];
  usage: Usage;
}

type Step =
  | { kind: "thinking"; ref: string; seconds: number | null; subject: string | null }
  | { kind: "narration"; ref: string; text: string }
  | { kind: "tool"; ref: string; block: Block; started_at: string | null; duration_ms: number | null }
  | { kind: "event"; ref: string; event: "task_finished" | "compacted" | "system"; title: string; links_to?: string }
  | { kind: "group"; label: string; steps: Step[] };   // 3+ consecutive same-kind
```

`ref` stays the positional `<message>.<block>` address, so lazy block loading
keeps working unchanged.

### 5.7 Expected wins

Estimates, to be measured at each phase against the numbers in section 0.

| Scenario | Today | Target |
|---|---|---|
| Open the 320-prompt chat | 9.7 MB, ≥1.3 s server + parse + render 2,095–9,153 rows | ~60 KB outline + ~150 KB of pages (gzip ~40 KB); first paint < 200 ms; < 30 rows mounted |
| Reopen any recent chat, or open it in a new browser tab | full fetch | paint from IndexedDB in < 50 ms, revalidate with 304 |
| Live chat update | up to ~4 s + full refetch | < 500 ms, a few KB |
| History listing first load | 1.2 MB raw | ~150 KB gzip, then deltas only |
| Sidebar with 1,000+ chats | `content-visibility` | virtualized, constant DOM |
| Switch between 3 open tabs | remount + refetch check | instant (`<Activity>`), no request |

---

## 6. Build order

Each step ships on its own, behind no long-lived branch. Sizes: S ≤ 1 day,
M 2–3 days, L 4–5 days of focused agent work including tests.

| # | Step | Delivers | Size |
|---|---|---|---|
| 1 | Quick wins | gzip; `staleTime: Infinity`, no refetch on focus; hover prefetch of chats in the sidebar; `asyncio.Event` SSE loop; 300 ms client batch | S |
| 2 | Rem scale instead of zoom | `--ui-scale` on `html` font-size; 90 px literals to tokens; remove Radix zoom wrappers and `uiScale.ts`; tokens from 2.3; Inter | M |
| 3 | Router and store | TanStack Router with the URL scheme in 1.2, `/chat/$chatId` first; backend serves the app for `/chat/*`; tabs as router state in zustand; Ctrl-click opens browser tabs; old tabs migrated; `?split=` replaces the subagent pane | M |
| 3b | Delta link | Delta project reader and matcher with shared fixtures; `/api/activity/by-project` and `/by-folder`; project badge in the chat header; project filter and grouping in the sidebar | M |
| 4 | Server turn model | `turns.py` with the rules in 3.2 for Claude and Codex first, then OpenCode, Gemini, Kilo; parse cache; outline and page endpoints; Markdown export built from turns; fixtures from real shapes (task-notifications, `[Thread:]` prefix, compaction, background) | L |
| 5 | New chat view | turn rows, summary row, step timeline with the 3.3 table, delegation cards, plain user bubbles, quiet footer, copy actions; shipped behind a "New chat view" setting, then default | L |
| 6 | Virtual, bottom-anchored list | LegendList, open at bottom, turn 0 header, load upward, minimap, `?turn=` jumps, chunked long timelines, find in chat | M |
| 7 | Persistence and one SSE per browser | IndexedDB persister, `navigator.locks` leader + BroadcastChannel, offline-first | S |
| 8 | Live tail | `watch=` events, append-only parsing, `turn` events merged with `setQueryData`, follow-the-end pill | M |
| 9 | Links table and T3 enricher | `links` table, adapters write edges, `t3state.py`, `family` endpoint, Agents tab, breadcrumb, "Open in T3 Code" | L |
| 10 | Activity states | `activity` in summaries from T3 DB and transcripts; Live now group; state dots; waiting-on popover; opt-in notifications | M |
| 11 | Overview, statistics, projects | `/`, `/stats`, `/projects`, `/projects/$projectId`; `timeseries` endpoint with `project=`; SVG charts | M |
| 12 | Machines | `/machines`, device fields, `PUT /api/devices`, peer health and version; optional `push` for robust peers | M |
| 13 | Agents page | `/agents` trees and swimlanes, automation lanes (Cadence) | M |
| 14 | Search | FTS5 index over the archive, `/search` page, palette integration, find in chat on the index | M |
| 15 | Spending and settings pages | move `SpendDialog` to `/spend`; settings routes; PWA install | S |

Suggested milestones: **1–3b** make the existing app faster, addressable and
linked to Delta in about a week. **4–8** are the new chat view, the core of the request. **9–10**
are the T3-aware hub features. **11–15** fill in the remaining pages.

### Risks

| Risk | Mitigation |
|---|---|
| T3 Code's state DB is internal and changes (it is already "v2") | Read-only, small tables only, gate on migration id and columns, disable cleanly on mismatch; CCS never depends on it for chat content. Fixture tests from a schema snapshot. |
| Locking or slowing T3 Code by reading a busy 900 MB WAL database | Short read-only connections, no long transactions, reads at most every 5 s and only on WAL change; WAL readers do not block T3's writer. Measure T3 Code's write latency before and after. |
| Turn grouping gets a source wrong (new record types appear often) | Unknown user-side records default to "real prompt" only if they contain typed text and no XML-like wrapper; a "Show raw records" toggle shows the old per-record view for any chat; `verify_sources.py` gains turn invariants (no turn starts with a task-notification). |
| LegendList with rows whose height changes on expand | Keep row content simple, animate height inside the row, rely on `maintainVisibleContentPosition`; T3 Code's `MessagesTimeline.tsx` shows the edge cases (and how much code they took), so budget time in step 6. |
| Removing CSS zoom changes every size | Step 2 alone, with before/after screenshots at the three tested window sizes. |
| Peers run older `ccsweb` | The hub builds turns, edges and activity from transcripts it already fetches and caches them; new peer endpoints are optional and feature-detected through `/health`. Friday MBP's poll rate never changes. |
| Persisted cache shows stale or deleted chats | `buster` = API schema version; SSE `changed: null` on connect revalidates everything; 404 handling as today. |
| Agent HTML escaping its sandbox | CSP `sandbox` header on the new endpoint, no `blob:` URLs, existing iframe sandbox and CSP; test that a preview cannot fetch `/api/sessions`. |
| CCS and Delta disagree on which project a chat belongs to | One path rule (`bridge.norm`) mirrored in CCS with the same test fixtures in both repos; `unmatched_count` is reported so drift is visible; Delta closed means cached projects, not wrong ones. |
| Breaking Delta's links | `/chat/<encodeURIComponent(id)>` and the `by-project` fields are a contract: add fields, never rename or remove them; bump `schema` only for breaking changes. |
| Scope creep into a T3 Code clone | CCS stays read-only: no composer, no sending, no approvals. "Open in T3 Code" hands off. |
