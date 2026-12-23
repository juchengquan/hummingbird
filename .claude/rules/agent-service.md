---
paths:
  - "services/agent-py/**"
  - "docker-compose.yml"
  - "scripts/codegen-agent-types.sh"
  - "apps/web/lib/shared/agent-py-types.generated.ts"
---

# Agent service (Python — Phases 0+1+2a)

`services/agent-py/` is the new Python agent service per
[`docs/PLAN-agent-api.md`](../../docs/PLAN-agent-api.md). **Phase 0**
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
| `services/agent-py/src/agent_py/executor.py` | `execute_start` — stamps handler, runs loop, updates task row terminal. The step fn is `make_anthropic_step_fn` by default; only `WORKER_STUB_MODEL` (tests) runs the stub. |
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

**Deploy target decided** — self-host on a small VM (Hetzner CX22 as
the named example, ~€4.5/mo; home server / NAS as a parallel option
if uptime is good). Reasoning in `PLAN-agent-api.md` §Host decision.
