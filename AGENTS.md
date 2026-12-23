# AGENTS.md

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

## Map

The detail of each area is in a rule file in `.claude/rules/`. Read the file before working in the area.
Claude Code loads it when you read a matching file. It does not load by itself in another tool, nor
when a session works in a worktree beside the directory it started in: read it there yourself. App
paths in the rule files are under `apps/web/`, as they are here.

| Working on | Read |
|---|---|
| Environment variables, the CSP and security headers, sandboxed frames | `settings.md` |
| SQL, migrations, RLS and grants, the run tables | `database.md` |
| agent-py: its layout, configuration, worker and deploy target | `agent-service.md` |
| The model allowlist, `/v1/runs`, agents (harnesses), the editor AI | `runs-and-agents.md` |
| The Zustand store and what it persists, the panels, theme, hydration | `app-state.md` |
| `docs/user-manual/`, or adding a user-facing feature | `user-manual.md` |

## Rules that hold everywhere

The full text is in the rule file named; where the two seem to differ, the full text holds.

- **Settings** (`settings.md`): the Next app reads only `NODE_ENV`, `CSP_MODE`, `NEXT_PUBLIC_*` and
  the build settings `NEXT_DIST_DIR` and `NEXT_OUTPUT` (its check also allows `NEXT_RUNTIME`);
  anything needing a secret belongs in agent-py. Env files are per app: a `.env` at the repo root
  stops both apps from starting. Never enable `MCP_ALLOW_PRIVATE_HOSTS` on a shared deployment. A
  new third-party origin the browser talks to goes in the CSP builder.
- **Database** (`database.md`): a new table or foreign key pointing at user-owned rows needs the
  restrictive `fk ownership` policies. `anon` and `authenticated` create `runs` and `run_jobs` rows
  only through their RPCs (agent-py's own connection is not limited), and a new column a route
  writes needs its GRANT. A task list reads only `mode = 'background'` runs. Migrate before
  deploying agent-py, with no older agent-py running.
- **App state** (`app-state.md`): the persisted store's shape is frozen. Adding or removing a
  persisted key needs a migration step and a new `STORE_VERSION`. Read large file fields through
  the blob helpers, never from the file row.
- **Agents** (`runs-and-agents.md`): a stored agent id is normalised with
  `agent_ids.canonical_agent` before use. An editor AI prompt changes together with its golden files.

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
bun run check        # typecheck + lint + check:migrations + unit tests (check:ci without build/audit)
bun run check:ci     # typecheck + lint + check:migrations + unit tests + build + audit:bundle (full CI gate locally)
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
- Runs in `proxy.ts` / a Node route and isn't browser-safe → `lib/server/` (it holds no secrets: Next reads only the variables the Settings rule above names; anything needing a secret belongs in agent-py)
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

## Development Patterns

- All panel content uses client-side rendering (`"use client"`)
- Zustand selectors are used for reactive state (`useStore(state => state.property)`)
- Tailwind classes are composed using the `cn()` utility from `lib/shared/utils.ts`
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

## Building issues

Issues are filed, built and merged through the `relay` skills (`file-issue`, `build-issue`; from
juchengquan/claude-osprey).

- **Base branch:** `dev`, the default branch; `main` holds only the first commit
- **Check:** `bun run check:ci && bun run check:agent-py && bun run contract:check && bun run codegen:agent-types:check`
- **Quick check:** `bun run typecheck && bun run lint`, and the test files the change reaches
- **Worktree setup:** `bun install --frozen-lockfile`; `cd services/agent-py && uv sync --frozen`
- **Protected paths:** the main checkout: build only in a worktree beside it
- **Generated files:**
  - `apps/web/lib/shared/contract/openapi.generated.ts` and
    `services/agent-py/src/agent_py/contract/models.py` via `bun run contract:gen`
  - `apps/web/lib/shared/agent-py-types.generated.ts` via `bun run codegen:agent-types`
  - `docs/user-manual/index.md` and `docs/user-manual/.feature-inventory.json` via
    `bun run docs:user-manual:build`
- **Must change together:**
  - `packages/contract/openapi.yaml` and both files generated from it
  - a migration and `apps/web/lib/shared/supabase/types.ts` (CI checks this)
  - an editor AI prompt and its golden files
- **Heavy areas:** `supabase/migrations/`, `services/agent-py/src/agent_py/runs/`, its
  `executor.py`, `poller.py` and `jobs.py`, and the store's `migrate.ts` and `persist.ts`
- **Hard rules:**
  > Never read, print or commit an `.env` file; this repository is public.
  > Never run anything that calls a paid model: `bun run eval:harness` only with `--dry-run` or
  > `--stub`.
  > Never connect to a hosted Supabase project; use the throwaway database `bun run test:db`
  > makes.
- **Review extras:** when the PR changes SQL, a migration, the executor or runs, `bun run test:db`
  (needs Docker)
- **CI wait:** 45 minutes
- **Approval label:** `ready-for-agent`
- **Sign-off:** none. No `Co-Authored-By` line in commits.
