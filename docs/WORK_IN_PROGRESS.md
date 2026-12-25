# History and UI work

## December 24, 2026 — two hubs (Fjora and friday-mba)

The owner asked for two hubs that each take in history and catch each other
up when they meet again.

- **What a hub does.** It indexes and archives its own chats and its peers'.
  `GET /api/hub/archive` lists its backup (id, content hash, summary; ETag
  from `index.json`), and `GET /api/hub/archive/{id}` returns one archived
  chat. Private (fleet) chats are left out of both. Every 10 minutes
  (`HubSync`, `ccsweb/hub.py`) a hub copies in the other hub's chats that are
  missing or newer, about one a second. It never deletes, and it skips chats
  whose origin is itself, so nothing echoes back.
- **Identity** is origin plus chat id: `@<device>/<id>`, for example
  `@notebook14/claude:…`.
- **One poller per slow machine.** In peers.json, `"hub": true` marks the
  other hub. `"fallback_via": "Fjora"` means "poll this peer only after Fjora
  has been unreachable for 15 minutes". Until then the peer's live rows are
  dropped and its chats are served from the archive. friday-mba lists
  notebook14 and friday-mbp that way, so the MBP still sees one listing
  request per 300 s.
- **Binding.** `--host` can be repeated. 0.0.0.0 is refused. Loopback trust
  applies only on the 127.0.0.1 socket, so a request to the tailnet address
  gets peer rules even from the same machine.
  - Fjora: `hub.cmd` runs `ccsweb --host 127.0.0.1 --host 100.104.186.2`.
  - Firewall rule `CCS hub 8787 (friday-mba only)`: inbound TCP 8787 for
    `C:\Program Files\Python312\python.exe` from 100.103.176.66, any profile.
  - `~/.ccsweb/allow` = 100.103.176.66.
  - Two older "Python" allow rules exist, but only for the Public profile;
    the Tailscale interface is Private.
- **Weekly manifest.** After a backup, `index.json` is copied to
  `~/.ccsweb/manifests/index-YYYY-MM-DD.json` once a week; 12 are kept.

## December 23, 2026 — tidy-up and speed

- **Navigation.** Top bar: Chats (default; `/` opens the last chat), Projects,
  Agents, Machines, Statistics. The counters that sat in the bar, Spending
  (`/spend` now redirects) and the old Overview live under Statistics as
  Overview, Trends and Spending. The archive button moved to Settings > Data.
- **No tabs.** The last 20 chats viewed are remembered and the 4 most recent
  stay mounted, so switching back is instant; Ctrl+K lists them.
- **Sidebar.** Two-line rows: who started the run (agent, automation,
  approval review; nothing for a person), title, time, then project, machine,
  how it ended and the tool logos (both when a T3 thread used Claude and
  Codex). Filters folded into one menu plus icon toggles. Right-click a chat
  for its details: prompts, tokens, cost, models, folder.
- **How runs ended.** `ending` on every summary: usage limit, error,
  interrupted, stopped, from the transcript and T3's last run status
  (`orchestration_v2_projection_runs`, thread id and status only). The Codex
  scan cache is at version 2, so the first start rescans once.
- **Chat view.** One-line header (title, project, ending; agents, find,
  layout and an info menu on the right). Model switches and Claude/Codex
  hand-offs inside a T3 thread are marked. Delegations are one compact line.
  Turn metadata shows on hover. The turn rail sits on the left and the whole
  rail is clickable. The records layout is now paged and virtualized like
  turns (it used to fetch and render the full transcript).
- **Timeline.** Packed by default: runs that don't overlap share a row, so a
  130-run family fits on one screen. The tree view is still there, denser.
- **Fixes.** The page no longer scrolls away (the reader panel clipped
  nothing). Times read "7:14 pm", "23 Dec, 7:14 pm", or with the year.
  Tables are about half as padded. Peers trust only the socket address
  (`proxy_headers=False`).
- **Hub autostart (Fjora).** Scheduled task `CCS hub` runs at logon,
  without a window (`conhost --headless`), as the user with no admin. It
  starts `~/.ccsweb/hub.cmd`, which runs `uv run --no-sync ccsweb` from
  `backend/` and restarts it 60 s after any exit. Output goes to
  `~/.ccsweb/hub.log`. To stop it completely:
  ```powershell
  Stop-ScheduledTask 'CCS hub'
  Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'hub\.cmd|ccsweb' -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId }
  ```
- **Measured.** Opening a chat from the sidebar: 50–200 ms when its outline
  is warm, about 1.2 s for a 400-turn chat parsed cold.

## December 23, 2026 — hub plan, steps 6 to 15

- **Long chats.** Turns render in a virtualized list (`@legendapp/list`) that
  holds position while older pages load; a minimap jumps to any turn, and
  `?turn=N` opens a chat at a turn.
- **Instant reloads.** The query cache persists to IndexedDB, so the history
  list and the last chats viewed paint from disk; one shared SSE stream
  revalidates them and unchanged data returns as 304s. An open chat follows a
  running agent by tailing only the new turns.
- **Families and activity.** Subagents, T3 Code delegations, approval reviews
  and forks are linked into a family (`links.py`, read-only T3 projection
  tables via `t3state.py`). Each chat shows what it is doing now: working,
  waiting on tasks, waiting on you, delegated, idle, settled, stalled.
- **Pages.** Overview (today against the 7-day average, a 26-week heatmap,
  busiest projects), Statistics (one measure over time split by tool, model,
  machine, client or project; every chart has a table view), Projects (Delta
  projects plus untracked folders), Machines (health, backup coverage,
  versions, per-machine poll settings with write-only tokens), Agents (runs
  that started other agents, as swimlanes with idle gaps folded). Project and
  Delta-derived data answers loopback callers only.
- **Search.** A trigram FTS5 index over every backup (prompts, answers,
  commands, paths, agent tasks) in `~/.ccsweb/search.sqlite`, updated as
  backups change. On 2,133 chats it is 455 MB and answers in 0.1–0.2 s.
  `/search` groups matches by chat and opens the matched turn; approval
  reviews are left out unless asked for, since they quote the chat they
  review. Ctrl+K jumps to a chat by title or to a page; Ctrl+F finds within the
  open chat (the list only renders what is on screen, so browser find can't).
- **Spending and settings** are pages now: `/spend`, and
  `/settings/{general,appearance,sources,machines,data}`. Data shows backups,
  the search index and pricing.
- **Installable.** `vite-plugin-pwa` makes CCS an installable app with an
  offline shell. The service worker precaches only built files; `/api` is never
  cached.

## December 23, 2026 — hub plan, steps 1 to 5 (docs/HUB_PLAN.md §6)

- **Quick wins.** Responses over 1 KB are gzipped (200 listing rows: 246 KB to
  25 KB). Live events go out within 0.1 s. Resting the pointer on a chat for
  80 ms prefetches it.
- **Scale.** The 130% UI is drawn with rem sizes on `html` instead of CSS zoom,
  so popovers, the sidebar and panel sizes no longer need zoom corrections.
- **Router and tabs.** Every chat has a URL (`/chat/<id>`, `?split=` for the
  side pane). Tabs and preferences are zustand stores; the last three tabs stay
  mounted with React `<Activity>`. Ctrl/middle-click opens a browser tab. The
  API serves the built app with an SPA fallback, so Delta's links open chats.
- **Delta.** A project filter in history, project names in search, and
  `/api/activity/by-folder` (loopback only).
- **Turns.** `ccsweb/turns.py` groups records into turns: a turn runs from one
  real prompt to the next. Task notifications, delegation results, compaction
  summaries and system records become steps or markers. `/outline` (chat header
  and every turn's header) and `/turns` (a page of turns plus the messages they
  cover, elided) carry ETags.
- **Turn view.** The default chat layout is now: the prompt as a plain bubble on
  the right, one "Worked for … · n thoughts · n tools · n agents" line that
  opens into a step timeline (`lib/steps.ts`), delegation cards, the answer, and
  a quiet footer. It opens at the newest 8 turns; older pages of 16 load as you
  scroll up, holding the turn on screen still, and the first turn always sits at
  the top. The header button switches back to every record as stored.
  On the 2,146-record Grove chat: outline 14 ms and newest page 30 ms (215 KB
  gzipped) once parsed, against 0.5 s and 4 MB for the whole transcript.

## December 22, 2026 — recovery after source-format changes

- **Codex SQLite history.** Codex Desktop migrated history into
  `thread_history_<n>.sqlite` (`legacy_to_paginated_v1`) and compressed older
  rollouts to `rollout-*.jsonl.zst` (1,049 files, about 1 GB). Before this fix
  they were invisible and restored tabs returned 404. `sources/codex_history.py` reads those threads read-only (WAL
  included) and renders messages, reasoning, commands, diffs, web searches, MCP
  calls, image views, compactions and spawned agents. Visible Codex chats went
  from 80 to 393. Migrated threads carry no per-request usage, so their cost is
  reported as unavailable rather than guessed.
- **Claude Code.** Transcript scans are cached by file stamp (relisting 2 s to
  0.02 s; opening a chat no longer rescans every transcript). Delegated runs in
  `<session>/subagents/agent-*.jsonl` are listed as agent runs, linked to their
  Agent/Task call through `.meta.json` `toolUseId`, and titled from their
  description. Running status combines the last turn's stop reason with recency.
- **Pricing.** Recorded spellings (`claude-opus-5-5`, provider prefixes, snapshot
  dates) resolve to catalog keys. Added Claude Opus/Sonnet 5.6, Sonnet 5.5,
  Haiku 5.5 (with its >100K tier), Opus 4.7/4.8 and Fable 5.1/5.2 standard rates.
  Claude pricing reads usage straight from the transcript. Results persist to
  `~/.ccsweb/cost-cache.json`, so a restart reprices only changed chats.
  `gpt-6.1-terra`, `gpt-6.2-sol`, `gemini-3-pro-preview` and `codex-auto-review`
  remain unpriced until verified rates are added.
- **UI.** Compact two-line history rows (about 55 px, was 91 px) with date
  headings while in latest order, a clear running count, a highlighted re-sort
  control when newer activity arrives, loading skeletons, a readable transcript
  measure, and a "no longer in your history" state with Close tab instead of a
  raw 404 error (404s are not retried or polled).
- **Measured.** Cold API start 20 s to 7.7 s (OpenCode's 4.4 GB database is most
  of the rest); costs return from the persisted cache immediately.

- **Compressed rollouts and exact counts.** `.jsonl.zst` rollouts are read
  through `zstandard` everywhere plain rollouts are (listing, transcripts,
  costs). Exact message counts no longer require opening a chat: a background
  worker (`sources/codex_scans.py`) reads each changed thread once, newest
  first, and persists the result to `~/.ccsweb/codex-scans.json`. The first full
  pass took about 15 s; later starts reuse it.
- **Other machines.** `peers.py` merges chat history from other machines running
  `ccsweb` on their Tailscale address. Configure `~/.ccsweb/peers.json`
  (`name`, `url`, optional `token` and `poll_seconds`). Remote ids are
  `@<device>/<source>:<id>`, rows show the device, and costs come from the
  machine that holds the files. A non-loopback request must come from an
  allowed Tailscale address (`CCSWEB_ALLOW_FROM` or `~/.ccsweb/allow`; WireGuard
  ties each tailnet IP to one device) or carry `CCSWEB_TOKEN`. `ccsweb --host`
  refuses a network address with neither.
- **UI.** The app is drawn at 130% (CSS `zoom` on `<html>`; breakpoints are
  pre-multiplied, see `lib/uiScale.ts`). History rows and source filters are
  neutral instead of colored per lab. HTML documents in chats render as source
  by default; Preview uses a sandboxed iframe with a CSP that blocks scripts,
  forms and network requests. Markdown links allow only http(s) and mailto.

### Live index instead of polling

- **Index.** `ccsweb/index.py` keeps every chat's summary in
  `~/.ccsweb/index.sqlite` (WAL), so a restart lists history instantly. The
  indexer reads each source when its files change (`watchfiles`, with per-tool
  `watch_paths`/`is_relevant` rules, at most every 2 s per source), sweeps every
  60 s because "running" expires with time, and polls each peer on its own
  `poll_seconds`. Requests only read the index; a source is read on the request
  path only if the index has never seen it.
- **Push.** `GET /api/events` is a server-sent event stream. Each `index` event
  names the chats that changed (`changed: null` after a reconnect means
  "refetch everything"). The browser merges events for 1.5 s, invalidates the
  listing queries and only the transcripts named, and polls nothing.
  `/api/sessions` and `/api/stats` are built once per index version, served as
  bytes and revalidated with ETags (304).
- **Frontend.** Query keys and options live in `lib/queries.ts`; `lib/live.ts`
  turns events into TanStack Query invalidations. History rows and transcript
  messages are memoized (structural sharing keeps unchanged objects), and
  off-screen rows and message bodies use `content-visibility: auto`. JS
  virtualization was not used because CSS `zoom` mixes zoomed and unzoomed
  measurements.
- **Pricing** reprices after index changes, at most once every 15 s, and a
  request during a pass queues exactly one more. OpenCode chats are keyed by
  their own figures instead of the shared database's file stamp, which changed
  on every write and forced a full reprice.
- **OpenCode** is opened `mode=ro` (falling back to `immutable=1`), so writes
  still in the WAL, such as a chat in progress, are visible.
- **Dead code removed:** the old pricing engine, catalog, YAML parser, sync and
  model cache, and unused `badge`/`separator` UI components.
- **Measured** (861 chats, three machines): listing 3–25 ms warm (was a full
  rescan on a 10 s poll), 304 revalidation 3 ms, sidebar scroll layout about
  1 ms per step. Use `localhost:5173` with Vite on its default host; binding
  Vite to 127.0.0.1 makes `localhost` pay about 220 ms per connection falling
  back from IPv6.

### December 23: an archive, not a mirror

- **Backups run by themselves.** `ArchiveWorker` (in `archive.py`) copies every
  changed chat, from every machine, into `~/.ccsweb/archive` after the first
  index pass and then every 10 minutes. Each manifest entry keeps the listing
  signature it was saved at, so only changed chats are read again, and the
  manifest is written once per run instead of once per chat. Other machines are
  read one chat at a time with a pause of `poll_seconds / 60` (5 s for the
  fragile Friday MBP); offline machines are skipped until they return. The
  toolbar button only starts a run early.
- **Deleted chats stay in history.** Claude Code deletes transcripts after 30
  days by default (`cleanupPeriodDays`). When a tool no longer has a chat, the
  registry lists the archived row (`from_archive`) and serves the archived
  transcript; rows show "Backup".
- **Who started a chat.** Claude records `entrypoint` (`t3-code`,
  `claude-desktop`, `cli`, `sdk-cli` for `claude -p`, `sdk-ts`/`sdk-py` for the
  Agent SDK); Codex records `originator` (T3 Code, Codex Desktop, `codex-tui`,
  `codex_exec`, or an app's own name). Summaries carry `client`,
  `is_automated` and `automation` (`sources/clients.py`). Cadence drives Codex
  through the app server from `cadence/.cadence/<job>-runtime`; its runs are
  filed under the cadence project as "Cadence comparison", "Cadence learning"
  and so on. Automated runs are hidden by default behind a sidebar toggle.
- **Pricing coverage.** Added GPT-6.1 Terra, GPT-6.2 Sol and Gemini 3 Pro
  Preview rates. `codex-auto-review` is listed under `included` (plan-only, not
  sold on the API) instead of counting as unpriced. Chats with no recorded usage
  are `no_usage`, not unpriced. Codex threads kept only as totals, and other
  machines' chats sent without an estimate, are priced from totals at one
  model's base rate and marked `approximate`. OpenAI gateway names such as
  `openai_token_sharing` match OpenAI rates. Unpriced chats went from 763 to
  about 25. The toolbar shows the API value again (recorded plus estimated).
- **UI.** Lab logos are back in brand colours. The source filter shows a few
  pinned sources (the busiest by default; pin or unpin in its menu) instead of
  one chip per tool, and machines are a menu instead of pills. Radix menus and
  tooltips cancel the page zoom on their wrapper, because Floating UI's screen
  coordinates were scaled by 1.3 and opened them 30% off.

### Prices from public lists (Modelly folded in)

CCS no longer keeps a hand-typed rate table (`verified_rates.json`); it went
stale whenever a model shipped and got GPT-5.6 Sol wrong ($4/$20 instead of
$5/$30). `pricing/catalog.py` now reads two lists maintained upstream:

- [models.dev](https://models.dev/api.json): per-provider prices, including
  gateways (OpenCode Zen and Go, GitHub Copilot, OpenRouter, NVIDIA), with cache
  rates and long-context tiers.
- [LiteLLM](https://github.com/BerriAI/litellm)'s
  `model_prices_and_context_window.json`: per-token prices, including
  Anthropic's 1-hour cache writes and `*_above_<N>k_tokens` tiers.

`PriceSync` downloads both at most once a day into `~/.ccsweb/prices/<list>/`
as zstd copies named by date, writing a new copy only when the content changed,
and reprices everything when one does. The dated copies are a price history: a
retired model that drops off the lists is priced from the last copy that had
it. A request is priced from, in order: `overrides.json` (hand corrections, empty
for now), the gateway's own entry, the lab's entry (LiteLLM, then models.dev),
then free tiers (`-free`, `:free`). `overrides.json` also lists plan-only models
(`codex-auto-review`) and spelling aliases. Together the two lists cover 43 of
the 44 paid models in this history; only `mai-code-1-flash-picker` is missing.

This replaces **Modelly** (`Repos/modelly`, `Repos/modelly-web`), the separate
price aggregator built for the same job. A review on December 23 found it did
not build, its data dated from August, its API only ran while its desktop
window was open, and it covered 32 of the 44 models, so keeping both made no
sense. Modelly's repositories carry a final commit pointing here. Subscription
and account tracking, which could have gone in either app, belongs in CCS.

### Delta link: chats filed under projects

Delta (`Repos/delta`, `127.0.0.1:8765`) is the user's project manager across
laptops: git checkouts, branches, unpushed work, T3 projects. The two apps link
read-only, and neither writes the other's data (`ccsweb/delta.py`).

- CCS reads Delta's `GET /api/projects` every 30 s (ETag, 304). When Delta's
  window is closed it runs `delta projects --json` at most every 10 minutes,
  and keeps the last copy in `~/.ccsweb/delta-projects.json`.
- A chat belongs to the project whose folder is the longest prefix of its cwd
  on the same machine, using Delta's normalisation (forward slashes, Windows
  paths casefolded, no trailing slash). `~/.t3/scratch` chats stay unmatched.
- `GET /api/delta` gives the UI each chat's project, branch and pending work
  (the badge in the chat header). `GET /api/activity/by-project` gives Delta
  chat counts, last chat, sources, clients, machines and the 5 latest chats
  with ready-made links. Both answer only callers on this machine, because
  Delta's list can name private folders.
- `/chat/<encodeURIComponent(id)>` opens a chat in the web app; the address bar
  follows the open tab. `CCSWEB_UI_URL` sets the host used in those links.

## October 2, 2026


The paused checkpoint was resumed and its remaining implementation and validation
completed. This file records the resulting behavior and follow-up boundaries.

## Publishing

- Feature branch: `fix/codex-history-and-loading`.
- Canonical remote: `github`, `mavenrank/conversational-chat-storer`.
- Publish through a pull request into `main`; the earlier repository migration
  is complete and does not need to be repeated.
- Local diagnostics, screenshots, chat samples, and logs remain in ignored
  `.migration/` and must not be committed.

## Delivered

- Codex CLI/Desktop history uses native identities and titles, includes local
  current and archived rollouts, keeps actual forks distinct, and attaches
  delegated runs and separate approval reviews to their parent. Modern display events and legacy
  records are deduplicated, including request usage. Native SQLite is read-only
  and supports WAL. Bounded head/tail and detail caches reduce listing work.
- Shared registry scans, full frontend pagination, periodic refresh, explicit UTC
  serialization, and local date display keep active history current. Counts that
  require opening a transcript are marked as incomplete.
- Fixed Markdown parsing stalls from Windows line endings and malformed headings.
- Added a shadcn-style sidebar with persistent desktop resizing and an accessible
  mobile drawer. Switching between mobile and desktop restores its pixel width.
  Agent transcripts use a resizable split when space permits and one readable
  pane with Back to chat when narrow.
- Geist Sans replaces monospace presentation. Compact typography, spacing,
  navigation, and transcript metadata fit small windows.
- Bundled source SVG logos, source badges and rails, and a clearly selected card
  with source-color fill, border, ring, and full-height rail. Title weight and
  width stay the same during selection; open-tab dots do not consume text width.
- Far-right Settings cog with theme, agent-history preferences, and cost coverage.
- Verified standard API pricing catalog dated 2026-10-02. Background pricing keeps
  source-recorded costs separate from estimates and preserves recorded zeroes.
  Per-request model/context tiers, cache categories, and response deduplication
  are covered by tests. Missing rates or usage remain partial or unavailable.
- Recheck explicitly starts a background refresh. Progress preserves the last
  completed totals, read failures can be retried, and active chats keep a marked
  last-priced snapshot while new usage is awaiting calculation.
- Codex running status comes from lifecycle events and recent progress. Completion
  and aborts clear it; stale unfinished turns become unknown. Compact spinners
  use eight steps over 1.6 seconds, one shared viewport observer, hidden-page
  pause, and reduced-motion support. No additional polling or frame loop.
- History keeps existing rows in place through refresh, appends new chats, and
  offers Sort by latest. Order survives filters, sidebar hide/show, and mobile
  transitions during a browsing session. Exact counts stay in the reader header
  so count loading cannot resize history rows.
- Guardian reviews have independent classification, relationships/counts, and a
  persistent Show approval reviews setting, off by default. Hiding reviews closes
  their pane while retaining cost and existing manual-backup coverage.
- Transcript tables have one visible grid and matched cell spacing, with
  consistent columns for uneven input and keyboard-accessible internal scrolling.
  Message copying offers one default action and distinct optional scopes, resolves
  selected collapsed blocks, and reports failures. Native Web/MCP rows preserve
  specific operations and identifiers.
- [Remediation checklist](REMEDIATION.md) links every requested fix to its issue,
  exact files, implementation status, and acceptance checks. PR #2 closes current
  issues when merged; Mermaid and backup work remain deferred.

## Validation

- Backend: 49 tests passed. Targeted Ruff checks passed for Codex/index, session
  models, registry, pricing modules, and their regression tests.
- Frontend: 10 tests passed, TypeScript checks passed, production Vite build passed.
- Read-only local verification matched all 360 native Codex thread identities:
  73 human chats, including 3 archives, 66 delegated runs, and 221 approval reviews.
  Modern display prose matched across 72 human chats; one uses the legacy format.
  Counts are a snapshot and grow as the source histories change.
- Codex listing measured 1.094 seconds cold and 0.033 seconds warm in that check.
- Live cost refresh processed 768 sessions with no read failures. Source-recorded
  totals matched the stats endpoint. Manual refresh and a complete stable Codex
  estimate passed. The cost snapshot returned in 0.024 seconds.
- The latest visibility API checks cover independent agent/review flags and
  unchanged recorded totals, with no failed cost reads. Aggregate counts are
  live snapshots rather than fixed expectations.
- Browser checks covered 1440×900, 772×489, and 390×844: light/dark selected-card
  contrast, source icons, keyboard resizing and width reset, desktop/mobile
  transitions, drawer focus and close behavior, persistent search, settings,
  narrow agent navigation, compact typography, and no horizontal page overflow.
- The latest browser pass also covers 1019×636, 772×489, and 390×844: steady order
  during concurrent activity, explicit sorting, separate Guardian visibility and
  pane closing, prompt/full-work clipboard contents and Escape dismissal,
  consistent light/dark table borders and phone keyboard scrolling, unchanged row
  geometry during real selection, and offscreen spinner animation stopping.
- Windows GPU counters expose the shared desktop process; a feature-specific GPU
  percentage cannot be isolated from concurrent desktop work. Animation workload
  is bounded as described above; no claim of zero GPU use is made.
- Broader Ruff checks have existing unrelated issues, including FastAPI Query
  defaults and line lengths. They were not included in this work.

## Scope for future work

- Regular ChatGPT and cloud-only Work histories are not imported. See
  [history sources](history-sources.md) for the local histories CCS reads.
- API estimates use current standard text rates rather than historical invoices
  or subscription charges. Premium tiers, regional modifiers, multimedia, tool
  fees, and cache storage fees are outside their scope. See [pricing](pricing.md).
- Missing model IDs, internal review models, and models without verified rates
  stay unknown. Updating rates requires a reviewed catalog update.
- Native source files and databases remain read-only. Diagnostics should compare
  current records rather than assume fixed prompt or session counts.
- Development preview runs on `127.0.0.1:5173`, with API on `127.0.0.1:8787`.
  The backend does not auto-reload; after backend edits restart only the verified
  CCS process. Logs and private validation artifacts remain in `.migration/`.
