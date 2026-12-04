# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Humm is a Next.js 16.4.6 chat assistant application with a multi-panel interface featuring chat, rich text editor (Plate.js), and file management capabilities. The Next app is the frontend only (no API routes, no server secrets); every API surface is served by the Python agent service, agent-py (`services/agent-py/`), which is required (wave 13 of `docs/PLAN-frontend-backend-split.md`, Q121).

**Layout.** The repo is a Bun workspace. The Next app lives in `apps/web/`
(its own `package.json`, `tsconfig.json`, `next.config.ts`); agent-py in
`services/agent-py/`. What both halves share stays at the root:
`packages/contract/`, `supabase/`, `config/` (the model catalog — the web
app imports it as `@config/*`), `e2e-live/`, `scripts/`, `docs/`. **App
paths in this file (`app/`, `components/`, `lib/`, `public/`, `e2e/`,
`proxy.ts`, `next.config.ts`, `playwright.config.ts`) are under
`apps/web/`.** Every command below runs from the repo root and delegates
into `apps/web` where it's the app's; `cd apps/web && bun dev` works too.

## Commands

```bash
# Development
bun dev              # Start development server on http://localhost:3000 (run agent-py too — see below)

# Build & Production
bun run build        # Build for production
bun run start        # Start production server

# Linting
bun run lint         # Run ESLint
bun run typecheck    # `tsc --noEmit` for the root's own code (scripts/, e2e-live/, packages/), then apps/web
bun run check        # typecheck + lint (fast — mirrors CI without build/audit)
bun run check:ci     # typecheck + lint + build + audit:bundle (full CI gate locally)
bun run test         # unit tests (scripts/run-tests.sh → apps/web/scripts/run-tests.sh, then scripts/ + packages/): excludes services/ (own CI jobs); coverage guards fail if a *.test.ts sits outside the configured roots
bun run test:e2e     # Playwright smoke: starts agent-py (stub harness) + a Next production build; see playwright.config.ts
bun run test:e2e:wire  # the runs task UI with its real provider over a fake /v1/runs + Supabase (e2e/tasks-wire.config.ts)
bun run test:e2e:live  # the real stack: Supabase containers, agent-py worker, Next build, scripted model; fails on any browser request to Next's /api/* (e2e-live/README.md)

# Agent service (Python — the one backend; the app needs it running)
docker compose up agent-py            # run service in container
docker compose up proxy agent-py      # + Caddy on :8080, same origin (NEXT_PUBLIC_AGENT_PY_URL=/; README "Same-origin backend")
WEB_UPSTREAM=web:3000 docker compose up --build proxy web agent-py   # the web image too (apps/web/Dockerfile, standalone; NEXT_PUBLIC_* are build args)
bash scripts/web-image-smoke.sh       # build + run those three and check them through the proxy (CI job `web-image`)
bun run codegen:agent-types           # regen lib/shared/agent-py-types.generated.ts
bun run codegen:agent-types:check     # CI mode — fail if drifted
bun run test:db                       # agent-py suite on a throwaway Postgres with every migration (needs Docker; mirrors the agent-py-db CI job) — run it for any change to SQL, migrations, the executor or runs
bun run test:db:upgrade               # a populated 0051 database migrated to 0052, read back through agent-py (agent-py-db CI job too)
bun run check:agent-py                # ruff check + ruff format --check + mypy + pytest (mirrors the agent-py CI job)
bun run fixtures:runs                 # re-record agent-py run streams for lib/client/runs tests (after changing runs output)
bun run fixtures:runs --background    # …and the background-run set (real executor on a throwaway Postgres; needs Docker)
bun run eval:harness --dry-run        # the harness-trials evaluation (H5): cases + a token estimate; --stub runs it free, --serve on real models (spends money; services/agent-py/README.md § Harness evaluation)

# Frontend↔backend contract (spec-first, docs/PLAN-frontend-backend-split.md)
bun run contract:gen                  # packages/contract/openapi.yaml → TS types + agent-py Pydantic models
bun run contract:check                # lint the spec + fail if generated outputs drifted (CI job `contract`)
CONTRACT_BASE_URL=http://localhost:8000 bun run contract:conformance   # run the conformance suite against a live backend

# Or to develop the agent service on the host:
cd services/agent-py && uv sync && uv run uvicorn agent_py.main:app --reload
# Auto-fix formatting before committing: cd services/agent-py && uv run ruff format . && uv run ruff check --fix .
```

> The agent-py CI job runs `ruff format --check` as a **separate step**
> from `ruff check` — `bun run check:agent-py` mirrors both, so run it
> (not just `ruff check`) before pushing agent-py changes.

## Architecture

### Tech Stack

- **Runtime**: Bun (package manager)
- **Framework**: Next.js 16.4.6 (App Router)
- **Language**: TypeScript 5.x
- **UI**: React 19.2.3
- **Styling**: Tailwind CSS 4 + shadcn/ui components
- **State**: Zustand 5.x with localStorage persistence
- **Editor**: Plate.js (Slate-based rich text)
- **Icons**: Lucide React

### Key Directories

Under `apps/web/`:

| Directory | Purpose |
|-----------|---------|
| `app/` | Next.js App Router pages and layouts |
| `components/ui/` | Base UI components (shadcn/radix) |
| `components/panels/` | Main content panels (chat, editor, sources) |
| `components/sidebars/` | Sliding sidebar components |
| `lib/client/hooks/` | Zustand stores and custom hooks |
| `lib/` | Runtime-fenced code (`client/`, `server/`, `shared/` — see "Frontend module conventions") |

### State Management

The app uses **Zustand** with localStorage persistence
(`lib/client/hooks/use-store.ts`):

- **Main store (`useStore`)**: Panel visibility, theme, conversations, messages, files, editor content
- **Session store (`useSessionStore`)**: Ephemeral state using sessionStorage (selected files for current session)

Key store interfaces:
```typescript
interface Conversation { id, title, messages[], createdAt, updatedAt, pinned }
interface Message { id, role: 'user' | 'assistant', content, timestamp }
interface UploadedFile { id, name, size, type, uploadedAt }
```

The store persists: theme, conversations, activeConversationId, files, documentContent, panel states, and panel widths.

**Slice layout** (`docs/PLAN-store-slice-split.md`). `use-store.ts` is a
thin composition + re-export hub: `AppState` is the union of per-entity
slice interfaces, and the `create()` body is one spread per slice. Each
slice lives in `lib/client/hooks/store/slices/<entity>.ts` and exports a
`<Name>Slice` interface + a `create<Name>Slice` factory (the standard
Zustand "slices pattern", typed against the full `StoreState` via
`SliceCreator<T>` so a slice can read siblings through `get()`). Slices:
`ui`, `chat`, `workspaces`, `conversations`, `messages`, `documents`,
`files`, `resources`, `conversation-files`, `mcp`, `url-bookmarks`,
`notes`, `artifacts`, `project-tasks`, `prompts`, `agents`. Selector
hooks (`useActiveWorkspace`, etc.) live beside their slice and are
re-exported from `use-store.ts` so consumer import paths don't change.

To find a mutator, open the slice named for its entity (e.g.
`deleteWorkspace` → `store/slices/workspaces.ts`). Cross-entity cascades
(`deleteWorkspace`, `deleteConversation`, `forkConversation`, file/MCP/
bookmark removals) live in the owning slice and reach siblings through
the shared `set`/`get`. The persist plumbing is split out too:
`store/migrate.ts` (`runMigrations` + `STORE_VERSION`) and
`store/persist.ts` (`partializeState` + `reviveAndPruneState`). **The
persisted localStorage shape + `STORE_VERSION` are a frozen contract** —
`store/persist.test.ts` pins the exact persisted key set, so adding or
removing a persisted key needs a matching `runMigrations` step + version
bump.

**Large blobs stay out of localStorage** (v32). `UploadedFile.imageDataUrl`
and `extractedFullText` live in IndexedDB (`lib/client/files/blob-fields.ts`);
`partializeState` strips them only once IndexedDB has committed them, and
they're usually absent from the in-memory row after a reload — read them via
`getFileBlobFields` / `getFileImageDataUrl(s)` / `useFileBlobFields`, never
`file.imageDataUrl` directly. A localStorage quota failure shows a
once-per-session toast (`store/quota-toast.ts`).

### Panel System

Uses Shadcn UI's `SidebarProvider` for a multi-panel layout:
- **AppSidebar**: Main navigation (left)
- **ChatSidebar**: Chat sessions list
- **SourcesSidebar**: File management
- **EditorSidebar**: Rich text editor (Plate.js)

Each panel is resizable and independently toggleable via the Zustand store.

### Theme

Default theme is `'dark'`. Theme is initialized synchronously from localStorage to prevent flash. Uses `suppressHydrationWarning` on the html element.

### Hydration Handling

Client-only time formatting is used to avoid hydration mismatches:
```typescript
function MessageTime({ timestamp }) {
  const [time, setTime] = useState("")
  useEffect(() => { setTime(formatTime(timestamp)) }, [timestamp])
  if (!time) return null
  return <>{time}</>
}
```

## Environment Variables

Each app has its own env file (wave 14, Q154):

- `apps/web/.env` (or `.env.local`; example `apps/web/.env.example`) —
  only `NEXT_PUBLIC_*` and `CSP_MODE`. The Next app reads nothing else (a
  check fails the build on any other `process.env` read, and `bun run
  audit:bundle` greps the bundle for every server secret's name — Q143).
- `services/agent-py/.env` (example `services/agent-py/.env.example`) —
  every server secret and setting; full table in
  `services/agent-py/README.md` § Configuration. agent-py finds it from
  its own package, whatever the start directory; `AGENT_PY_ENV_FILE`
  names another file, and empty reads none (agent-py's test suite and
  both e2e stacks set it empty so a developer's keys never reach them).

A value both halves need is set in each (`NEXT_PUBLIC_SUPABASE_URL` /
`SUPABASE_URL`). A repo-root `.env` / `.env.local` is read by neither:
both apps refuse to start while one exists (Q155), and `bun run
env:split` writes the two files from it (refuses to overwrite, prints key
names only) — then remove the root file.

**The frontend (Next):**

- **agent-py URL** (`NEXT_PUBLIC_AGENT_PY_URL`) — where the browser
  reaches agent-py (`/` behind the same-origin proxy; README "Same-origin
  backend"). A deploy without it still builds, but the app (share pages
  too) shows a full-page "This deploy has no backend configured" screen
  pointing at the setup docs (Q137).
- **Supabase** (`NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`)
  — optional. Enables password sign-in and cloud sync of workspaces,
  conversations, files, and conversation assets. Without it the app runs
  anonymously on `localStorage` only; the auth UI is hidden. The session
  stays in `@supabase/ssr`'s cookie storage in the browser (Q144).
- **Content-Security-Policy** (`CSP_MODE`) — optional, `report-only`
  (default) | `enforce` | `off`; unset/unknown → `report-only`.
  `proxy.ts` (Next 16's renamed middleware) mints a per-request nonce,
  puts the policy on the request (Next reads the nonce from it and stamps
  its own scripts; `app/layout.tsx` reads `x-nonce` for the inline theme
  script — so every page renders dynamically, and Next stays a server,
  Q128) and on the response. The policy is a pure builder in
  `lib/server/security/csp.ts` (nonce + `'strict-dynamic'` scripts,
  `'unsafe-inline'` styles, the Supabase (https only — nothing subscribes
  to Realtime) and `NEXT_PUBLIC_AGENT_PY_URL` origins in `connect-src`). Reports go to agent-py's `POST /v1/csp-report`
  (logged as one `{"evt":"csp_violation",…}` line each); with no agent-py
  URL the policy carries no `report-uri` (Q140). Static headers (nosniff,
  Referrer-Policy, Permissions-Policy, X-Frame-Options, production HSTS)
  live in `next.config.ts` `headers()`. A new third-party origin the
  browser talks to must be added to the builder. Live-artifact and
  MCP-app iframes never use `srcdoc` (it would inherit the app policy and
  block their scripts under `enforce`): they load the static shell `GET
  /sandbox/frame` (`app/sandbox/frame/route.ts`, excluded from the proxy
  matcher) with `sandbox="allow-scripts"` and post the HTML in
  (`components/live-artifact/sandboxed-frame.tsx`, protocol in
  `lib/shared/sandbox-frame.ts`); the shell sends its own always-enforced
  CSP from `lib/server/security/sandbox-frame.ts` (inline + pinned CDNs,
  `connect-src 'none'`, `frame-ancestors 'self'`). `lib/server` is just
  these two modules now. See `docs/SECURITY.md` for reading reports and
  when to flip to `enforce`.

**agent-py** (details and defaults: `services/agent-py/README.md`
§ Configuration):

- **Model providers** — `ANTHROPIC_API_KEY` (+ `ANTHROPIC_BASE_URL`),
  `AI_GATEWAY_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY` (DeepSeek's
  Anthropic-format endpoint, routed before the Gateway for `deepseek/*`),
  `MINIMAX_CN_API_KEY` + `MINIMAX_CN_BASE_URL` (M3.1 Flash and M3 only;
  also `generateImage`), `OLLAMA_BASE_URL` (+
  `OLLAMA_API_KEY`; the `ollama` provider's `allowInsecureBaseUrl` lets a
  loopback / private host through — only for endpoints you control). Each
  catalog model (`config/models.json`) is served by the first configured
  provider in its `routes` (`config/providers.json`); `GET /v1/models`
  lists what runs. With no provider configured there is no mock answer:
  the picker and the chat say so plainly, pointing at the setup docs
  (Q131).
- **Supabase (server side)** — `SUPABASE_JWT_SECRET` or a JWKS URL
  (verifies the browser's access token), `SUPABASE_DB_URL` (the direct
  connection: worker, scheduler, reconciler, runs), `SUPABASE_URL`.
- **Require sign-in for AI** (`REQUIRE_AUTH_FOR_AI`) — optional, default
  off. `true`/`1` refuses anonymous runs and anonymous calls to the
  signed-out endpoints with `401 { code: "auth_required" }`; `/v1/extract`
  is served without its vision pass. Strict values; anything else fails
  closed. The client maps `auth_required` — and any 401 to a call it
  sent without a token (agent-py answers those `401 auth`, Q142) — to a
  "Sign in required" bubble / toast with a Sign in action
  (`lib/client/auth/auth-required.ts`).
- **Trusted proxy hops** (`TRUSTED_PROXY_HOPS`, default `1`;
  `CLIENT_IP_HEADER`) — how agent-py takes the client IP for its per-IP
  limits: the `X-Forwarded-For` entry that many places from the right
  (left entries are client-spoofable), or a single-value header a trusted
  edge overwrites. **A reverse proxy in front of agent-py is required for
  per-IP limits.** See `docs/SECURITY.md`.
- **MCP** — `MCP_ENCRYPTION_KEY` (cloud-mode MCP credentials;
  `openssl rand -base64 32`; never persisted; rotating it invalidates
  stored credentials) and `MCP_ALLOW_PRIVATE_HOSTS` (default off; only
  the exact value `true` lets MCP traffic reach loopback / RFC 1918 /
  `.local` hosts — a dev MCP server — re-checked at connect time;
  link-local and cloud-metadata stay blocked; any value other than
  `true` / `false` / empty stops the service at boot). Never enable it on
  a shared deployment.
- **Code interpreter** (`CODE_SANDBOX_BASE_URL` and `CODE_SANDBOX_*` caps)
  — `runCode` in a local **microsandbox** microVM (airgapped; the
  `sandbox` extra), registered only where a startup check passes;
  absent → no `runCode` (no mock). `services/agent-py/README.md` § Code
  interpreter; `docs/PLAN-execution-sandbox.md`.
- **Vision document extraction** (`VISION_MODEL`) — the catalog model
  `/v1/extract`'s best-effort PDF vision pass uses (must be flagged
  `supportsVision` and served); unset → the first such model; none → no
  vision pass.
- **Worker / scheduler / reconciler** — `WORKER_DRY_RUN`,
  `SCHEDULER_ENABLED`, `RUNS_RECONCILE_*`, `TASK_NO_WORKER_TIMEOUT_MINUTES`
  (below, § Agent service).
- **Agents** (`RUNS_AGENTS`, default `native`; the former id `standard`
  is accepted as its alias, with a startup warning) — the agents
  (harnesses) the deploy offers a chat run, comma-separated; served only
  when also implemented (`deep` / `claude-sdk` need their extras,
  `stub-alt` stub-only; below, § Agent service → Agents).

SQL lives under `supabase/migrations/` as numbered files applied in order (`0001_schema.sql`,
`0002_rls_policies.sql`, `0003_storage.sql`, `0004_conversation_files.sql`,
`0005_mcp.sql`, `0006_url_bookmarks.sql`, `0007_file_full_text.sql`,
`0008_message_compression.sql`, `0009_search_file_sections.sql`,
`0010_message_generated_images.sql`, `0011_prompts.sql`,
`0012_tasks.sql`, `0013_task_checkpoint.sql`,
`0014_task_jobs.sql`, `0015_workspace_canvas.sql`,
`0016_project_mode.sql`, `0017_prompts_workspace.sql`, … `0031_rls_fk_ownership.sql`,
`0032_task_job_lease.sql`, `0033_message_generated_files.sql`,
`0034_task_write_hardening.sql`, `0035_task_schedule_limits.sql`,
`0036_task_job_stale_lease_backfill.sql`,
`0037_validate_artifacts_kind_check.sql`, `0038_mcp_pgcrypto_schema.sql`,
`0039_mcp_upsert_foreign_id.sql`, `0040_task_worker_liveness.sql`,
`0041_runs_on_tasks.sql`, `0042_one_live_resume.sql`,
`0043_answer_once.sql`, `0044_message_turn_persona.sql`,
`0045_background_tasks_correct.sql`, `0046_chat_answer_once.sql`,
`0047_task_identity_and_caps.sql`, `0048_task_read_flags.sql`,
`0049_subagent_exit_entry.sql`, `0050_task_refusal_hints.sql`,
`0051_profile_chat_backend.sql`, `0052_runs_rename.sql`,
`0053_saved_items.sql`) — see `docs/SUPABASE_SETUP.md`
for the hosted-cloud run order, or `docs/SUPABASE_LOCAL.md` for the
local Supabase CLI path (Docker-based, no cloud account needed). For
verifying the file full-text retrieval pipeline end-to-end after
schema or extraction changes, see `docs/SUPABASE_TEST.md`.

**RLS convention (0031).** Every user-data table's permissive `own …`
policy checks the row's own `user_id`; `0031_rls_fk_ownership.sql` adds a
RESTRICTIVE `<table>: fk ownership (insert|update)` policy requiring every
FK to a user-owned table to point at a row with `user_id = auth.uid()`.
A new table (or new FK column) referencing user-owned rows needs the same
restrictive pair, otherwise a user can hang rows off another user's data
via PostgREST.

**Worker tables are not user-writable (0034/0035).** `anon` /
`authenticated` cannot INSERT `runs` or write `run_jobs`; runs are
created with the `create_run` / `create_task_run` RPCs and enqueued with
`enqueue_run_job`. `runs` UPDATE is column-granted to `status` / `finished_at`
/ `updated_at`, and a trigger only allows a live run → `cancelled` /
`failed`. `task_schedules` is column-granted (no `last_run_at` /
`last_run_task_id`), with a trigger enforcing a coarse cron floor and
20 enabled schedules per user; agent-py's schedule routes validate the
exact ≥ 5 min gap. The worker (agent-py, DSN role) is unaffected. A new column a route must write
needs a matching column GRANT.

**The run tables (0041, renamed in 0052).** A run is one row of `runs`
(its log `run_events`, numbered per run; background runs' queue
`run_jobs`), a **task** a background chain: its root run, the resumes
and the sub-agents (`parent_run_id`). Name a new table, column or
function by that rule: row-level → *run*, chain-level → *task*
(`cancel_task`, `mark_task_delivered`, `task_schedules`,
`project_tasks.task_id` keep the word). Cut over with agent-py stopped:
there are no compatibility views. `mode` is
`background` (default — every pre-0041 row and writer) or `interactive`
(runs in agent-py's API process, never queued: a `run_jobs` trigger
refuses them). The thread is `thread_id` (= the conversation id, no FK);
background rows also keep `conversation_id = thread_id`, interactive
rows have `conversation_id` NULL (their conversation may not have synced)
and are deleted with their conversation by a trigger. Interactive runs
are created with the `create_run` RPC (idempotent on the client-minted
id). One live resume per interrupted run (0042): the unique partial
index `runs_one_live_resume` on `previous_run_id` (rows not `failed` /
`cancelled`), surfaced by `create_run` as 23505 with that constraint
name → `409 run_already_resumed`. **Task identity (0047):** every row
has `root_run_id` (its task's first run: a resume's root is its previous
run's, a sub-agent's its parent's; set by the `runs_identity` insert
trigger, no FK), `research`, and — on a root — `result_delivered_at`
(written only through `mark_task_delivered`). A task's current run is
`public.task_run_is_current(t)` / `public.task_current_run_id(t)` (Q75).
At most 5 active top-level tasks per user: `create_run` /
`create_task_run` raise 54000 (`409 limit_reached`), resumes exempt;
schedule fires go through `create_scheduled_task`, which creates the
task already failed at the cap. Each **question** (paused task +
question id) has one winner (0045, Q57/Q58): a runs-API resume refuses a
question a queued / running `respond` job holds (`409
run_already_answered`), `enqueue_run_job` refuses a `respond` to a
question a resume holds or the task doesn't wait on, and a background
resume that set `answers_applied_at` (written before any side effect)
holds it forever. So does an interactive (chat) one (0046, Q63): agent-py
stamps it before its answers take effect, under the user's task lock, and
`create_run` answers a later resume 23505 constraint
`runs_answer_applied` → `409 run_answer_applied` once it has ended (the
paused run stays `interrupted`, Q64). **Background invariants (0045):** terminal is final (a
trigger); cancel = `cancel_task` = the whole task, a child is only
skipped (Q60); the sub-agent barrier is the `runs_ended` /
`runs_deleted` triggers, never a worker's decrement; every multi-row
writer locks in one order — conversation key share →
`private.lock_user_tasks` → task rows → job row. Migrate before deploying
agent-py, with no older agent-py running. **A task list only sees `mode = 'background'`** — a new
reader of `runs` for tasks must filter on it too.

## Frontend module conventions

`lib/` is split into three folders by runtime. The folder name tells you
where the code runs, and a fence import at the top of each file enforces
the boundary at build time:

| Folder | Runtime | Fence | Allowed imports |
|---|---|---|---|
| `lib/client/`  | Browser only | `import "client-only"` | `@/client/*`, `@/shared/*` |
| `lib/server/`  | Node only (`proxy.ts`, the sandbox-frame route) — since wave 13 just `security/csp.ts` + `security/sandbox-frame.ts` | `import "server-only"` | `@/server/*`, `@/shared/*` |
| `lib/shared/`  | Isomorphic (pure, no I/O) | none | `@/shared/*` only |

Path aliases (`tsconfig.json`): `@/client/*`, `@/server/*`, `@/shared/*`.
ESLint enforces the same convention via `no-restricted-imports` in
`eslint.config.mjs`. After a production build, run `bun run audit:bundle`
to confirm no server-only paths or secret env-var names leaked into
`apps/web/.next/static/chunks/*.js`.

When adding a new file, classify by runtime first:
- Touches `window`, `document`, `localStorage`, React hooks, or Zustand store → `lib/client/`
- Runs in `proxy.ts` / a Node route and isn't browser-safe → `lib/server/` (it holds no secrets: Next reads only `NODE_ENV`, `CSP_MODE` and `NEXT_PUBLIC_*`; anything needing a secret belongs in agent-py)
- Pure types, Zod schemas, helpers, constants → `lib/shared/`

## API contract

Frontend → backend communication is centralised in `lib/client/api-client.ts`
(and the runs client under `lib/client/runs/`). Components and hooks must
call `apiClient.*` (or read URLs from `apiUrls.*` for libraries like Plate
that take a URL string) — never `fetch` a backend path directly. Every
call goes to agent-py (`NEXT_PUBLIC_AGENT_PY_URL`); an account-bound call
without a session goes tokenless, and the client reads agent-py's `401`
as "Sign in required" (Q142). The wire shapes are pinned by the spec-first contract
(`packages/contract/openapi.yaml` → generated TS types + agent-py's
Pydantic models; run events in `packages/contract/RUN_EVENTS.md`), by
`lib/shared/api-schemas.ts`, and by `docs/API.md`.

When adding a new endpoint, follow the checklist at the bottom of
`docs/API.md`: it goes into the contract and agent-py — Next has no API
routes.

## One backend

agent-py (`services/agent-py/`) is the only backend (Q121). It serves
chat (interactive runs on `/v1/runs`), tasks (background runs, the
worker, the scheduler, the no-worker reconciler), the editor AI, the
signed-out calls, MCP, share links, schedules, memory, embeddings, file
links and CSP reports. The chat-backend switch, the in-Next API routes
(`app/api/**`) with the `lib/server` code behind them, agent-ts
(`services/agent-ts/`, Q129), agent-py's old `/v1/chat` route and the
Vercel Cron (`vercel.json`) were removed in wave 13. A future TypeScript
backend would be another deploy URL, started fresh against the contract's
conformance suite — not a user setting. See
[`services/README.md`](services/README.md).

## Agent service (Python — Phases 0+1+2a)

`services/agent-py/` is the new Python agent service per
[`docs/PLAN-agent-api.md`](docs/PLAN-agent-api.md). **Phase 0**
shipped the scaffolding (FastAPI + JWT auth + OpenAPI codegen).
**Phase 1** added a background job poll loop (`run_jobs`) in dry-run
mode — claims a job, structured-logs it, releases it back. **Phase 2a**
added the executor pattern end-to-end: TaskEvent IR, RunEmitter,
RunStore writes, the agent loop, a per-user opt-out, and the
executor. Later phases added the real model + tools, `continue` /
`respond`, subagents and lease-based crash recovery; then the runs API,
chat and every other surface. **agent-py is required** — the app's only
backend and the task executor for every user.

Stack: Python 3.12 · FastAPI · uv (package manager) · PyJWT ·
asyncpg · structlog · pytest · ruff · mypy.

| Path | What |
|---|---|
| `services/agent-py/src/agent_py/main.py` | FastAPI app + endpoints. Lifespan owns the DB pool + the poller task. |
| `services/agent-py/src/agent_py/auth.py` | Supabase JWT verification middleware (HS256 against `SUPABASE_JWT_SECRET`; ES256 / RS256 against the project's JWKS, `jwks.py`). |
| `services/agent-py/src/agent_py/settings.py` | `pydantic-settings` config. Reads `services/agent-py/.env` (`AGENT_PY_ENV_FILE` overrides; empty = none); refuses to boot while a repo-root `.env` exists. |
| `services/agent-py/src/agent_py/model_allowlist.py` | Model allowlist — every `config/models.json` id, each with its target (provider + the id it knows the model by) and its catalog flags. Loaded + validated at `create_app`. |
| `services/agent-py/src/agent_py/model_routes.py` | Which provider serves each model (wave 10): `config/providers.json` + the variables it names, all spoken to in the Anthropic Messages format; one SDK client per provider with explicit credentials. |
| `services/agent-py/src/agent_py/db.py` | asyncpg pool lifecycle. Open on startup if `SUPABASE_DB_URL` is set; close on shutdown. |
| `services/agent-py/src/agent_py/jobs.py` | `claim_next_job` (Phase 1) + `release_job_to_queue` (Phase 1 dry-run) + `mark_job_done` / `mark_job_failed` (Phase 2a settlement). |
| `services/agent-py/src/agent_py/events.py` | TaskEvent IR — status / step_start / step_end / token / result. Shape mirrors `lib/shared/agent/events.ts`. |
| `services/agent-py/src/agent_py/emitter.py` | RunEmitter — monotonic seq, settle-once. |
| `services/agent-py/src/agent_py/store.py` | RunStore — `append_event` (idempotent on `(run_id, seq)`), `update_run`, `set_task_handler` (`metadata.handler = 'python'`), `is_run_cancelled`. |
| `services/agent-py/src/agent_py/runner.py` | `run_agent_loop` — pure orchestration with injected RunStepFn. |
| `services/agent-py/src/agent_py/feature_flag.py` | Per-user **opt-out** — `auth.users.raw_app_meta_data->>'agent_backend'` absent / `'python'` → Python executes; any other value → opted out (job + task failed up front). DB error → unknown → release + retry. |
| `services/agent-py/src/agent_py/executor.py` | `execute_start` — stamps handler, runs loop, updates task row terminal. Step fn is a Phase 2a stub; Phase 2b swaps in the real model call. |
| `services/agent-py/src/agent_py/poller.py` | Async tick loop. Dispatch tree: dry-run → release; live + opted-out user → fail job + task; live + task already terminal → job done, no run; live otherwise → execute `start` / `continue` / `respond` under a heartbeated lease, then mark_done/failed. |
| `services/agent-py/tests/` | The agent-py suite: `bun run check:agent-py` runs it without a database (the Postgres tests skip); `bun run test:db` runs every test on a throwaway Postgres with every migration; `bun run test:db:upgrade` stops it at 0051, seeds what 0051's writers left and checks 0052 upgrades it (`test_migration_0052_upgrade_pg.py`; `TEST_DB_LAST_MIGRATION` in `scripts/test-db.sh`). |
| `services/agent-py/harness_eval/` | The harness-trials evaluation script (H5, wave 7) — not part of the service or its image: drives a running agent-py over `/v1/runs` for each task × agent × model, writes transcripts + a summary. `bun run eval:harness`; `services/agent-py/README.md` § Harness evaluation. |
| `services/agent-py/Dockerfile` | Multi-stage uv build, slim runtime, non-root user. Build context is the **repo root** (`docker build -f services/agent-py/Dockerfile .`) so the image ships `config/models.json`. |
| `docker-compose.yml` (repo root) | Spins up the agent service alongside `bun dev`. |
| `apps/web/lib/shared/agent-py-types.generated.ts` | TS types generated from FastAPI's OpenAPI doc — the **source of truth** for the Python ⇄ TS contract. Regen with `bun run codegen:agent-types`. CI fails on drift via `codegen:agent-types:check`. |

**Configuration:** `SUPABASE_JWT_SECRET` (HS256 tokens) or a JWKS URL
(`SUPABASE_JWKS_URL`, else derived from `SUPABASE_URL` — ES256 / RS256
tokens from Supabase's asymmetric signing keys) is required for any
auth-protected endpoint (with neither, those endpoints return 503 — a
distinct signal from 401 so monitoring can alert on misconfig).
`SUPABASE_DB_URL` is required to enable the poller — must be the
**direct** Postgres connection (`db.<project>.supabase.co:5432`), NOT
the transaction pooler (`*.pooler.supabase.com:6543`), because
`FOR UPDATE SKIP LOCKED` needs an open transaction. With it empty,
the poller no-ops every tick (`/healthz` + `/readyz` still respond).
`WORKER_DRY_RUN` defaults to `true` (Phase 1 contract); set it
`false` in any deployment that should run tasks — nothing else executes
them. With it `false`, Python runs **every** user's tasks unless the
user is opted out via `auth.users.raw_app_meta_data->>'agent_backend'`
(app metadata — service-role only; `raw_user_meta_data` is
user-writable and ignored). Absent or `'python'` → executed; any other
value (e.g. `'off'`) → the job and task are failed up front ("Background
tasks are disabled for this account"). To opt a user out:
`UPDATE auth.users SET raw_app_meta_data = COALESCE(raw_app_meta_data,
'{}'::jsonb) || '{"agent_backend":"off"}'::jsonb WHERE id = '<uuid>';`
(undo: `raw_app_meta_data - 'agent_backend'`). Safety net: agent-py's
no-worker reconciler (`runs/reconcile.py`, `RUNS_RECONCILE_*`) fails a
task still `queued` and never started after
`TASK_NO_WORKER_TIMEOUT_MINUTES` (default 10) with "No task worker
available" — but only when no worker has executed anything in that
window (`task_worker_active_within`, migration 0040), so a busy worker's
backlog waits instead. Schedules are fired by agent-py's scheduler,
which is on wherever its worker runs (Q130). These settings go in
`services/agent-py/.env`.

**Model allowlist:** agent-py (wave 10) accepts
every `config/models.json` id and serves each on its provider
(`model_routes.py`): the catalog's `routes`, first configured provider
first, all in the Anthropic Messages format (the AI Gateway, OpenRouter,
Ollama, Minimax, DeepSeek), with an `anthropic/*` model sent to Anthropic directly
(its `anthropicModelId`) when `ANTHROPIC_API_KEY` is set. Keys:
`AI_GATEWAY_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `MINIMAX_CN_*`, `OLLAMA_*`. A catalog id without a provider is 503, any
other id 400 `unknown_model`; `GET /v1/models` lists what runs, and the
browser's picker follows it (`lib/shared/served-models.ts`). Forced tool
calls run on a model only if it's `supportsStructuredOutput`, else on the
default; `supportsTools: false` / `thinksUnprompted` are agent-py's own
flags. `AGENT_DEFAULT_MODEL` (default `anthropic/claude-haiku-4.5`) covers a
model-less request, the suggestion chips and those structured calls, and
must be in the catalog or the service won't boot. agent-py finds the
catalog by walking up from the package, or via `MODELS_CONFIG_PATH`
(`providers.json` beside it). Adding an `anthropic/*` model means setting
its `anthropicModelId` too. Details: `services/README.md` § Model allowlist.

**Runs API (`/v1/runs`, Phase 2 of `docs/PLAN-frontend-backend-split.md`).**
Seven endpoints in `routers/runs.py`: `POST /v1/runs` (start — AG-UI
`RunAgentInput`, options in `forwardedProps`; interactive → `200` AG-UI
SSE, background → `202`), `GET /v1/runs` (list), `GET /v1/runs/{id}`,
`GET /v1/runs/{id}/events` (rejoin from a `<seq>` / `<seq>.<k>` cursor),
`POST /v1/runs/{id}/cancel`, and for tasks (wave 6) `POST
/v1/runs/{id}/answers` (a sub-agent run answered in place, Q59) and
`POST /v1/runs/{id}/delivered` (Q77). The run model lives in
`services/agent-py/src/agent_py/runs/` — `wiring.py` builds every service
(stores, event logs, encoder, stream, harness, driver) and is the one
place to swap an implementation; a run is a `runs` row for a
signed-in caller with `SUPABASE_DB_URL`, else in memory. Event mapping
and stream rules: `packages/contract/RUN_EVENTS.md`. Settings:
`REQUIRE_AUTH_FOR_AI` (refuses anonymous runs) and
`RUNS_*` (lease/heartbeat, reaper interval, memory TTL/cap, per-IP
rate limits — `services/agent-py/README.md` § Configuration).
`RUNS_STUB_HARNESS=true` swaps the native harness (today's chat loop,
needs `ANTHROPIC_API_KEY`) for a model-free stub — for the contract
conformance suite (`CONTRACT_RUNS_STUB=1`) only.

**Agents (harness trials wave 3, contract 0.9.0; ids since wave 9,
0.11.0).** A run names the agent (harness) that runs it in
`forwardedProps.agent` (absent = `native`, agent-py's own loop on the
Anthropic Messages SDK, `runs/native_harness.py`); the frontend never
knows what runs behind an id (Q8). The ids and labels: `native`
(Native), `deep` (Deep Agents (LangChain)), `claude-sdk` (Claude Agent
SDK). **`standard` is the native agent's former id (H38)**, accepted as
an alias at every input — `forwardedProps.agent`, `RUNS_AGENTS`, the
catalog's `agents`, a stored run's `runs.metadata.agent` on resume —
through `agent_ids.canonical_agent`; old rows are not rewritten, so a
new reader of a stored agent id must normalise it too. `runs/agents.py`
is the registry (agent id → harness factory): an agent is served when
`RUNS_AGENTS` lists it (default `native`, always served; unknown ids
stop boot) **and** a harness is registered and its extra installed
(`deep` / `claude-sdk`); the test agent `stub-alt` exists only under
`RUNS_STUB_HARNESS=true` (the e2e smoke sets
`RUNS_AGENTS=native,stub-alt`). Which models may run an agent is the
catalog's per-model `agents` (`config/models.json`, validated at boot).
`GET /v1/models` lists each model's `agents` (`native` first); `POST
/v1/runs` refuses `400 unknown_agent` / `agent_interactive_only` (any
agent but `native` on a background run, H3) / `agent_unavailable`
before any row, and records `runs.metadata.agent` / `.handler` on an
interactive run. A resume runs on the paused run's agent, whatever it
names (H26: its stored state belongs to that harness). Adding an agent
= a `HarnessAdapter` + a factory in `_FACTORIES` + catalog `agents`.
The web app's **Agent** menu (`lib/shared/run-agents.ts`,
`lib/client/hooks/use-run-agent.ts`) saves the choice per chat
(`Conversation.runAgent`, local-only, store v38; the native agent is
never stored — v42 drops a saved `standard` / `native`); while the
model (one setting for every chat) doesn't offer it, the chat runs
Native with a toast but keeps its choice (H27).

**Editor AI (`/v1/ai/command`, `/v1/ai/complete`, wave 9 / Phase 4).**
agent-py serves the Plate editor's AI menu and ghost text, signed in or
out (the editor's own-key setting is gone, Q124). The browser renders the
document to text (`components/editor/ai/`); the prompts live in agent-py
(`services/agent-py/src/agent_py/editor_ai/`), pinned by its own frozen
golden files (`tests/fixtures/editor_ai_parity.json`,
`editor_ai_streams.json`, each naming the commit it was generated at —
Q141). Change a prompt there and update the golden files with it
(`services/agent-py/README.md` § Editor AI).

**Deploy target decided** — self-host on a small VM (Hetzner CX22 as
the named example, ~€4.5/mo; home server / NAS as a parallel option
if uptime is good). Reasoning in `PLAN-agent-api.md` §Host decision.

## Development Patterns

- All panel content uses client-side rendering (`"use client"`)
- Zustand selectors are used for reactive state (`useStore(state => state.property)`)
- Tailwind classes are composed using the `cn()` utility from `lib/utils.ts`
- Components are organized by feature (panels, sidebars) rather than by type

## Working with PRs

- **Auto-subscribe to every PR you create.** Immediately after a
  successful `mcp__github__create_pull_request`, call
  `mcp__github__subscribe_pr_activity` with the same `owner`, `repo`,
  and the new PR's `pullNumber` — without waiting for the user to ask.
  Then handle CI failures and review comments as they arrive, per the
  PR-activity-event guidance in the system prompt.
- If the user explicitly says not to watch a particular PR, skip the
  subscribe for that one — but the default is on.

## User manual

The user-facing manual lives under `docs/user-manual/`. The top-level
`index.md` and the `.feature-inventory.json` are generated; the
per-topic pages are hand-written. To keep the manual in sync with the
codebase:

```bash
bun run docs:user-manual:build      # regenerate inventory + index.md
bun run docs:user-manual:check      # exit 1 if either is out of date
bun run docs:user-manual:roundtrip  # verify pages agree with inventory
```

When you add a new user-facing feature (a panel, a slash command, a
new env var, etc.), run the build. The new id will appear under
`## Unmapped (action needed)` in `index.md`. Write a page that
documents it, add the `<!-- pages-for: <id> -->` front-matter, and add
a `PAGE_MAP` entry in `scripts/build-user-manual-toc.ts`.
