# agent-py — Phase 2a (executor pattern + feature flag)

Python implementation of the Hummingbird agent service — **the app's
only backend** since wave 13 of `docs/PLAN-frontend-backend-split.md`
(Q121): the Next app has no API routes and no server secrets, so every
API surface (chat and tasks on `/v1/runs`, the worker, the scheduler,
the editor AI, the signed-out and account-bound calls, CSP reports) is
served here, and every server setting below is this service's.
`/v1/chat` (the AI SDK stream) is gone; chat is an interactive run.

- **Phase 0**: FastAPI scaffolding + JWT auth + OpenAPI codegen.
- **Phase 1**: read-only `task_jobs` (now `run_jobs`) poll loop in
  dry-run mode.
- **Phase 2a (this build)**: live mode + per-user feature flag +
  executor that drives the agent loop end-to-end. Step fn is a stub
  emitting a canned event stream — proves the executor pattern;
  real model + tools land in Phase 2b. (Since: the real model and
  tools. The stub is no fallback any more — see
  [Background tasks](#background-tasks-wave-5c).)

See [`docs/PLAN-agent-api.md`](../../docs/PLAN-agent-api.md) for the
full phased plan.

## What's in Phase 2a

- Everything from Phase 0+1 (health, readiness, auth, OpenAPI
  codegen, asyncpg pool, `claim_next_job` with SKIP LOCKED, dry-run
  release).
- **`events.py`** — TaskEvent IR (status / step_start / step_end /
  token / result), shaped to match `apps/web/lib/shared/agent/events.ts` so
  rows from either producer flow through the same projection.
- **`emitter.py`** — RunEmitter with monotonic `seq`, settle-once
  semantics. A late callback past the terminal event is silently
  dropped.
- **`store.py`** — append_event (idempotent on `(run_id, seq)`),
  update_run (status / step / finished_at patch), set_task_handler
  (`metadata.handler = 'python'` for postmortem audit),
  is_run_cancelled (cheap probe between steps).
- **`runner.py`** — `run_agent_loop`: pure orchestration, RunStepFn
  injected. status → start_step → step → end_step → cancel-check →
  loop, or settle on done / max_steps.
- **`feature_flag.py`** — `python_executes_for_user` reads the
  per-user opt-out `auth.users.raw_app_meta_data->>'agent_backend'`
  (see "Who executes tasks" below). Defensive on every shape; a DB
  error returns "unknown" and the poller releases the job.
- **`executor.py`** — `execute_start(pool, payload)`: stamps handler,
  builds emitter with DB sink, runs the loop, updates task row to
  terminal, returns `ExecutorOutcome(settled, error)`.
- **Poller** extended: live mode (`WORKER_DRY_RUN=false`) → dispatch
  to the executor and `mark_job_done` / `mark_job_failed`, unless the
  user opted out (see "Who executes tasks" below) → the job and task
  are failed up front with a clear error.
- **Tests**: 62 total (+35 vs Phase 1) covering event IR / emitter
  invariants / runner control flow / feature-flag shapes / executor
  happy/cancel/error paths / poller dispatch decision tree.

## What's in Phase 1

- Everything from Phase 0 (health, readiness, auth smoke test, JWT
  middleware, Dockerfile, OpenAPI codegen).
- **`db.py`** — asyncpg pool lifecycle. Pool opens on app startup
  when `SUPABASE_DB_URL` is set; closes on shutdown.
- **`jobs.py`** — single-statement `claim_next_job` using `FOR UPDATE
  SKIP LOCKED`. `release_job_to_queue` returns claimed-in-dry-run jobs
  to the ready set (the TS worker that picked them up then is gone).
- **`poller.py`** — async tick loop owned by the FastAPI lifespan.
  Claim → log → release. Survives transient errors. Cancellation
  propagates cleanly on shutdown.
- **`/readyz`** now reports `supabase_db_configured` + `db_pool_open`.
- pytest suite up to 27 tests (Phase 0's 10 + 17 new for db/jobs/poller).

## What's NOT in Phase 2a

- The real model call. The step fn is a stub. **Phase 2b** swaps it
  for an Anthropic SDK call streaming through the runner.
- Tool implementations. Phase 2b adds webFetch / webSearch /
  searchFiles.
- `continue` / `respond` actions. Phase 3 handles HITL pause/resume.
- MCP client. Phase 3.
- Checkpoint reads + writes (`save_checkpoint` / `load_checkpoint`).
  Phase 3 lands them alongside `continue`.
- A real `SELECT 1` reachability check on `/readyz`. Phase 2b if false
  positives surface; today `db_pool_open` is the closest proxy.

## Run locally

Requires Python 3.12+ and [uv](https://github.com/astral-sh/uv).

```bash
cp services/agent-py/.env.example services/agent-py/.env   # agent-py's settings
cd services/agent-py
uv sync                     # resolve + install (creates .venv)
uv run uvicorn agent_py.main:app --reload --port 8000
```

Then:

```bash
curl localhost:8000/healthz
# → {"status":"ok","service":"agent-py","version":"0.1.0"}

curl localhost:8000/readyz
# → {"status":"ok","checks":{
#       "supabase_url_configured":false,
#       "supabase_db_configured":false,
#       "jwt_secret_configured":false,
#       "db_pool_open":false}}
```

With `SUPABASE_DB_URL` set, startup logs show the poller starting:

```
lifespan.poller.started interval=5.0 dry_run=True
```

Whenever a `run_jobs` row goes ready, the poller logs:

```
poller.claimed       job_id=… task_id=… user_id=… action=continue attempts=1
poller.released      job_id=… released=True reason=dry_run
```

To exercise auth, set `SUPABASE_JWT_SECRET` and mint a test token (any
HS256 signer works — the secret is shared with Supabase's `auth.users`
JWT signer in production).

## Run via Docker

```bash
# Context is the repo root: the image ships config/models.json (the model allowlist).
docker build -f services/agent-py/Dockerfile -t agent-py .
docker run -p 8000:8000 \
  -e SUPABASE_URL=https://your.supabase.co \
  -e SUPABASE_JWT_SECRET=your-jwt-secret \
  -e SUPABASE_DB_URL=postgresql://... \
  agent-py
```

Or use the repo-level `docker-compose.yml` to spin up alongside the
Next.js dev server (see top-level `CLAUDE.md`); it reads
`services/agent-py/.env` (`env_file`). The app needs this
service: without `NEXT_PUBLIC_AGENT_PY_URL` it shows a "This deploy has
no backend configured" screen (Q137).

### Behind the same-origin proxy

`docker compose up proxy agent-py` also starts a Caddy reverse proxy
on <http://localhost:8080> (`.docker/proxy/Caddyfile`): `/v1/*`,
`/healthz` and `/readyz` reach this service, everything else reaches
the Next dev server on the host. Set `NEXT_PUBLIC_AGENT_PY_URL=/` so
the browser calls `/v1/...` on that origin (in `apps/web/.env`)
(`docs/PLAN-frontend-backend-split.md` Q21).

```bash
curl localhost:8080/healthz   # → this service, via the proxy
```

- **Client IP.** The per-IP rate limits (`rate_limit.py`) key on the
  `X-Forwarded-For` entry `TRUSTED_PROXY_HOPS` places from the right.
  Caddy discards any client-sent `X-Forwarded-For` and sets it to the
  peer it saw, so there is exactly one trusted hop; the compose file
  pins `TRUSTED_PROXY_HOPS=1` and clears `CLIENT_IP_HEADER` (Caddy
  passes arbitrary headers through, so a platform header would be
  client-controlled). A deployment with more proxies in front (a CDN
  plus Caddy, say) raises the hop count to match.
- **CORS.** None needed and none configured: the browser sees one
  origin. The bearer JWT still goes on every request, so moving the
  service to its own origin later is a configuration change.
- **SSE.** The proxy flushes every chunk (`flush_interval -1`) and does
  not compress, so run event streams (`/v1/runs`) arrive unbuffered.

## Error responses

Every non-streaming error is the flat envelope the frontend and the
contract (`packages/contract/openapi.yaml`, `ApiError`) expect — never
FastAPI's default `{"detail": ...}`:

```jsonc
{ "code": "auth", "message": "Invalid token." }                 // 401
{ "code": "invalid_request", "message": "body.storagePath: Field required",
  "issues": [{ "loc": ["body", "storagePath"], "msg": "Field required", "type": "missing" }] } // 422
```

The exception handlers live in `src/agent_py/error_envelope.py`
(installed by `create_app()`); status codes and exception headers
(`WWW-Authenticate`, `Retry-After`) pass through unchanged.

- **Raise** `HTTPException(status_code=..., detail={"code": ..., "message": ...})`
  — the dict is returned flat; extra keys (`reason`, `status`, ...) are
  kept. Prefer this: pick a `code` the contract already names.
- A **string** `detail` still works: its `code` comes from the status
  table `STATUS_CODES` in `error_envelope.py` (400/422 `invalid_request`,
  401 `auth`, 403 `forbidden`, 404 `not_found`, 405
  `method_not_allowed`, 408/504 `timeout`, 409 `conflict`, 413
  `payload_too_large`, 415 `unsupported_content_type`, 429 `rate_limit`,
  500 `unknown`, 502 `provider`, 503 `unavailable`; any other 4xx
  `invalid_request`, any other 5xx `unknown`).
- **Request validation** keeps FastAPI's 422, as `invalid_request` with
  the problems in `issues` (`loc` / `msg` / `type` only — the caller's
  input is not echoed).
- An **uncaught exception** is a 500 `{"code": "unknown", "message":
  "Internal server error."}`; the exception is logged, not echoed.
- Hand-built responses (the body-size middleware's 413 / 400) use
  `error_body(code, message)` from the same module.

In-stream errors on a run's SSE stream (`RUN_ERROR`) are a separate
protocol (`packages/contract/RUN_EVENTS.md`) and are unaffected.

## Run tests

```bash
uv run pytest               # all tests
uv run pytest -v            # verbose
uv run ruff check .         # lint
uv run ruff format --check . # format
uv run mypy src             # type check
```

CI runs all four on every PR — see `.github/workflows/ci.yml` (job
`agent-py`).

From the repo root, `bun run test:db` runs the suite on a throwaway
Postgres with every migration (job `agent-py-db`; needs Docker).
`bun run test:db:upgrade` stops that database at 0051, seeds it, applies
0052 and reads every row back through agent-py (the worker's claim, the
runs API, a cancel);
`TEST_DB_LAST_MIGRATION=<nnnn>` stops `scripts/test-db.sh` after any
migration, listing the rest in `AGENT_PY_TEST_DB_PENDING`.

## Share links (`/v1/share`)

`routers/share.py` (HTTP) + `shares.py` (SQL) — the Python side of
sharing, mirroring the Next.js routes and `lib/server/share/resolve.ts`.
Contract: the `sharing` operations in `packages/contract/openapi.yaml`.

| Operation | Auth | What |
|---|---|---|
| `POST /v1/share` | bearer | Body `{kind: "conversation", conversationId}` or `{kind: "document", documentId}` → `{token, kind}`. Ownership check + insert in one transaction under the caller's RLS (`store._set_user_context`). Token: 16 random bytes, base64url, 22 chars (same as Next). Foreign / missing target → 404; body cap 16 KiB. |
| `DELETE /v1/share/{token}` | bearer | Stamps `revoked_at` under the caller's RLS → `{ok: true}`; another user's token and an unknown one are the same 404. |
| `GET /v1/share/{token}` | **none** | What the share pages render (`ResolvedShare`: title, messages or document body, `createdAt` — no user ids). Reads with the pool's own role (the service-role equivalent), filtering every target read by the share creator's `user_id`. Unknown, revoked, foreign-target, no-DB and read errors are all the same 404 `not_found`. Rate limited: 60 / minute / client IP (in-process). At most 1000 messages (PostgREST's default `max_rows`, which bounds the Next.js resolver). |

All three need `SUPABASE_DB_URL`; without it create / revoke answer 503
and the public read answers 404 (as the Next.js page does without the
service-role key).

## Runs (`/v1/runs`)

The runs API of [`docs/PLAN-frontend-backend-split.md`](../../docs/PLAN-frontend-backend-split.md)
Phase 2 — contract: the `runs` operations in
`packages/contract/openapi.yaml`, events per `packages/contract/RUN_EVENTS.md`.
`routers/runs.py` (HTTP) reads every service from `runs/wiring.py` (the
wiring seam: stores, event logs, encoder, harness, stream, driver).

| Operation | Auth | What |
|---|---|---|
| `POST /v1/runs` | bearer or none | Body: AG-UI `RunAgentInput`, options in `forwardedProps`. Interactive (default) → `200` SSE, executed in this process by `runs/driver.py`; background → `202 {runId, status}`: `create_run` + `status: queued` (seq 1) + `enqueue_run_job('start')` in one transaction, then the poller runs it. Client-minted `runId`: the owner's repeat (same thread + mode) replays; any other use of a taken id → `409 run_id_conflict`. `resume[]` must answer exactly the open interrupts of `forwardedProps.previousRunId` (else `409 invalid_state`); one live resume per interrupted run (0042 — a second is `409 run_already_resumed` until the first fails or is cancelled). A chat resume stamps itself before its answers take effect (`RunInput.apply_answers` → `mark_answers_applied`, 0046); once a stamped one has failed, been cancelled or reaped, its interrupts are `409 run_answer_applied` for good (Q63) — one that ended before applying frees them. A background resume (Q41) answers a top-level background run: the new run's checkpoint is the paused run's plus the answers, which the executor applies in its first step (`resume_answers.py`); a question being answered through the old respond route is `409 run_already_answered` (per question, 0045); one whose answer an earlier resume applied stays `409 run_already_resumed` (Q57). A background resume may narrow `allowedMcpServerIds` (Q51). A failed enqueue creates no run. A background start keeps `workspaceId`, `requireApprovalFor`, research mode (35 steps by default; the research prompt, `task_prompt.py`) and `allowedMcpServerIds` in `config`, and refuses `attachments` (Q49, `400 invalid_request`). Anonymous: interactive only, `X-Run-Token` in the response. |
| `GET /v1/runs` | bearer | The caller's runs, newest first, `threadId` / repeated `status` / `parentRunId` / `mode` filters, keyset token paging. |
| `GET /v1/runs/{id}` | bearer or `X-Run-Token` | The `Run` resource. Missing / foreign / wrong token → the same 404. |
| `GET /v1/runs/{id}/events` | bearer or `X-Run-Token` | Replay after `after` / `Last-Event-ID`, then live, then the closing event (from the row). Malformed or out-of-range cursor → 400. |
| `POST /v1/runs/{id}/cancel` | bearer or `X-Run-Token` | Idempotent; returns the run as it now stands. |

**Where runs live.** Signed-in runs are `runs` rows (migration 0041,
renamed from `tasks` in 0052; `runs/repository_pg.py`: owner-scoped
calls run as the user under RLS, system writes as the DSN role). Anonymous runs — and signed-in runs when
`SUPABASE_DB_URL` is unset — live in memory (`runs/repository_memory.py`)
until `RUNS_MEMORY_TTL_SECONDS` after they end, then 404. Without a
database, background runs answer `503 unavailable` ("Supabase is not
configured."), like the schedules routes; interactive runs still work.
Migration 0052 and this service move together (Q162): stop agent-py,
apply it, start an agent-py built from the same commit.

**Interactive execution (Q28).** The driver runs the harness detached
from the request (a dropped connection does not stop the run; the
stream is a reader of the run's event log, so a retry or a rejoin gets
exactly the same events). It heartbeats the run's lease every
`RUNS_HEARTBEAT_SECONDS`; a heartbeat finding the row no longer live
(cancelled through another replica, or reaped) stops the harness — the
cross-process cancel path. A cancel served by this process reaches the
run at once. The maintenance loop (every `RUNS_REAPER_INTERVAL_SECONDS`)
fails interactive runs whose lease lapsed (`worker_lost` — never handed
to another process) and drops expired in-memory runs. Shutdown fails
this process's live runs as `worker_lost`.

**Anonymous runs (Q16/Q20).** `X-Run-Token` (192 random bits; only its
SHA-256 is kept) is the run's only credential, accepted by status,
rejoin and cancel; `startRun` uses a presented token only to recognise a
retry of its run or a resume of its interrupted run. `REQUIRE_AUTH_FOR_AI`
refuses anonymous starts with `401 auth_required`. Per-IP limits:
`RUNS_RATE_PER_MINUTE` (everyone) plus `RUNS_ANONYMOUS_RATE_PER_MINUTE`,
`RUNS_ANONYMOUS_DAILY_BUDGET` and `RUNS_ANONYMOUS_MAX_CONCURRENT` →
`429 rate_limit`.

**Ephemeral runs (wave 12, Q135/Q136, contract 0.8.0).**
`forwardedProps.ephemeral: true` — the Explain-selection popover's runs,
on a temporary thread no conversation owns. Kept in the in-memory store
and log like an anonymous run, even signed in with a database (so never a
`runs` row, never in `GET /v1/runs`, dropped `RUNS_MEMORY_TTL_SECONDS`
after it ends), while staying the user's: their bearer reads, rejoins and
cancels it (`RunServices.stores_of_run`) and `RUNS_RATE_PER_MINUTE`
counts it. The native harness offers it **no tools** — it ignores the
skills, MCP servers, local MCP servers and AG-UI `tools` it was sent and
drops `askUser` / `renderUI` — and asks for no suggestions, so it never
runs a tool or pauses. With `mode: background`, `previousRunId` or
`resume[]` it is `400 invalid_request`.

**What runs wire to** (`runs/wiring.py`, one instance of each per
process). Event logs: `runs/event_log_pg.py` over `run_events` for
signed-in runs with a database, `runs/event_log_memory.py` (TTL'd,
capped — a run past a cap fails `limit_reached`) otherwise. Streams:
`runs/stream.py` with the AG-UI encoder of `runs/agui_encoder.py`; a
stream pulls its first frame before answering, so a cursor beyond the
log is `400` before any byte is sent. The driver emits through
`runs/coalescer.py` (text deltas merged before they get a seq). The
harness is `runs/native_harness.py` — today's chat loop
(`chat_loop.py`) as an adapter, AG-UI history → model input by
`runs/history.py` — or the model-free stub under `RUNS_STUB_HARNESS`.
That is the `native` agent (label Native; `standard` until harness
trials H38, contract 0.11.0 — still accepted as an alias wherever an
agent id comes in: the request, `RUNS_AGENTS`, the catalog, and a
stored run's `runs.metadata.agent` on resume, through
`agent_ids.canonical_agent`; stored rows are not rewritten). A run may
name another with `forwardedProps.agent` (contract 0.9.0, harness trials
H2/H3): the agent registry `runs/agents.py` maps each served agent id to
a harness (`RUNS_AGENTS`, below), refuses an unknown / unoffered one or
any but `native` on a background run (`400 unknown_agent` /
`agent_unavailable` / `agent_interactive_only`) before any row exists,
and an interactive run records it in `runs.metadata.agent` /
`.handler`. The `claude-sdk` agent (harness trials wave 6) is
`runs/claude_sdk_harness.py` — see [The Claude SDK agent](#the-claude-sdk-agent) below.

#### The `deep` agent (harness trials)

`runs/deep_harness.py` runs an interactive run on LangChain
**deepagents** (`create_deep_agent`, pinned exactly in the `deep` extra,
imported only when `RUNS_AGENTS` lists `deep`). The model is a
`ChatAnthropic` on the route's own SDK client, so every configured
provider serves it; the system prompt, the tools (skills, cloud and local
MCP, memory, `askUser` / `renderUI`, the client's tools), the taint rules
and the result hooks are the native harness's, and so are the events
(`tool_output`, image / file parts, steps). deepagents' filesystem is cut
to `read_file` on its in-state backend (never disk). A gated call pauses
through LangGraph `interrupt()`; the run's LangGraph thread is stored in
`runs.checkpoint` (capped by `RUNS_CHECKPOINT_MAX_BYTES`) and a resume
continues from it — without it (an anonymous run's expired state) the
resume fails `invalid_state`. Interactive runs only (`400
agent_interactive_only`).

Planning and sub-agents are always on (wave 5, H10, H32):

- **Planning** — deepagents' `write_todos` (`TodoListMiddleware`). Each
  call is a `plan` event with the whole list (`hummingbird.plan`;
  statuses `pending` / `in_progress` / `completed`, ids the positions),
  not a tool card; the model still gets the tool's result. Chat keeps the
  plan in its run view but doesn't draw it yet.
- **Sub-agents** — deepagents' `task` tool with one in-process
  `general-purpose` sub-agent: the run's model, route, tools, gates and
  system prompt (plus a short sub-agent framing), no planning and no
  `task` of its own (depth 1). A `task` call is a `handoff` `enter` (the
  description as its subgoal) … `exit` (→ `SUBAGENT_STARTED` /
  `SUBAGENT_FINISHED`) inside the call's step; the sub-agent's tool calls
  stream as the parent's do, its text does not — what it reports is the
  `task` call's result. Its approvals and `askUser` pause the whole run;
  the checkpoint holds the sub-agent's state too, and a resume continues
  inside it. At most `DEEP_MAX_PARALLEL_SUBAGENTS` (default 3) `task`
  calls start per model turn (later ones get an error result); every
  model call, the sub-agents' included, spends the run's `maxSteps` —
  `DEEP_DEFAULT_MAX_STEPS` (default 20) for a `deep` run whose request
  sets none.
- **Virtual files** stay in the run's state (`StateBackend`, so in the
  checkpoint); no disk backend is reachable.

The module docstring has the details; `tests/test_deep_harness.py` drives
it over a scripted Anthropic wire.
An interrupted run stores its harness checkpoint with its outcome
(`runs.checkpoint` / memory); the run that resumes it reads it as its
own owner and continues the turn with the full tool results. Unknown
`forwardedProps.model` → `400 unknown_model` before any row exists.
`forwardedProps` are parsed by `runs/options.py` (`RunOptions`; the
contract-0.4.0 options are typed there but not acted on until wave 5b),
and local MCP credentials are taken out of `state["hummingbird.localMcp"]`
into `RunInput.local_mcp_credentials` (`runs/credentials.py`: memory
only, never stored or logged). The native harness is assembled from
hooks — system prompt sections, tool contributors, taint seeds, the
model resolver, the post-success step (`runs/hook_types.py`), registered
in `runs/harness_hooks.py` — and every tool call gets the run-scoped
`RunToolContext` (client key, per-IP budget, `localFilesOnly`), anonymous
runs included. The citation verifier client is `verify_client.py`. The
maintenance loop also runs `runs/compaction.py`'s retention sweep every
10 min when a database is configured (compact ended interactive logs
after 24 h, purge them — and the run's stored checkpoint — after 30
days; background logs and checkpoints untouched).

## Harness evaluation (harness trials wave 7)

`harness_eval/` is the evaluation script of
[`docs/PLAN-harness-trials.md`](../../docs/PLAN-harness-trials.md) (H5):
a fixed task set run on each agent × model, measured, with transcripts
for the owner to judge quality. It is a client of `/v1/runs`, not part
of the service (not in the image), and agent-agnostic: it names agents
by id (`forwardedProps.agent`) and runs whatever the target's `GET
/v1/models` offers for each model, so a new agent needs no change here.

```bash
cd services/agent-py              # or `bun run eval:harness …` from the root
uv run python -m harness_eval --dry-run              # the cases, run count, a token guess; calls nothing
uv run python -m harness_eval --stub                 # end to end on the stub harness: free
uv run python -m harness_eval --serve --env-file /path/to/services/agent-py/.env   # real models: spends money
uv run python -m harness_eval --url http://127.0.0.1:8000 --agents native,deep --models anthropic/claude-haiku-4.5
uv run python -m harness_eval --report harness_eval/results/<dir> --prices prices.json   # re-render, with costs
```

- **Target.** `--serve` starts this checkout's agent-py on a free port
  (`uvicorn`, never `docker compose`) reading its own `.env` — the
  provider keys come from there (`--env-file` names another; the script
  reads only which keys are set, never prints a value) — with
  `RUNS_AGENTS=native,deep,claude-sdk` (`--serve-agents`) and limits
  sized for one client running cases back to back (the anonymous start
  limits, the per-IP web-tool window). `--url` uses a running agent-py
  as it is (a `429` is waited out); `--stub` runs the model-free stub
  (`RUNS_STUB_HARNESS=true`, no env file). Runs are anonymous and
  interactive, so no Supabase is needed.
- **Cases.** `--only` / `--skip` tasks, `--agents` (`standard`, the
  native agent's id before H38, is read as `native`, as it is in an
  older target's model list), `--models` (default
  `anthropic/claude-haiku-4.5` and `minimax/minimax-m3.1-flash`, those the
  target serves). A combination the target doesn't offer is listed as
  skipped, not called. Before real runs it prints the count and a token
  guess and asks (`--yes` skips the prompt; without a terminal it
  refuses).
- **Tasks** (`harness_eval/tasks.toml`, format in `tasks.py`): plain chat,
  two reasoning tasks without tools, one web search, a multi-step
  research task, independent sub-questions (delegation), `webFetch` gated
  by approval (approved, and denied), an `askUser` turn, a three-turn
  conversation, a summary of a given text, a strict output format; and,
  optional (`--include-optional`), `runCode`. A task's `needs` names
  tools the deploy must offer (`webSearch` needs `TAVILY_API_KEY`;
  `--serve` reads that from the `.env`'s key names, `--tools` overrides),
  else it is skipped. Each has a "what a good answer looks like" note;
  nothing is graded automatically. Pauses are answered as the task says
  (approve / deny, a canned `askUser` answer or choice; a `renderUI` part
  is declined) with a resume run per RUN_EVENTS.md § 4.2, and a
  multi-turn task sends the history as the browser does (Q15: the user
  messages and the assistant's text).
- **Output** (`harness_eval/results/<UTC time>/`, gitignored; `--out`):
  `summary.md` (tasks × agent · model: outcome, wall time / time to first
  token, tokens in / out, model steps / tool calls; totals per agent ·
  model), `by-task/<task>.md` (every case's answer one after another),
  `transcripts/<case>.md` (user messages, answers, each run's text,
  reasoning, tool calls with input and trimmed output, plan / sub-agent
  events, pauses and answers, the measurements), `results.json`,
  `events/<case>.jsonl` (every AG-UI event with its arrival time) and,
  with `--serve` / `--stub`, `agent-py.log`.
- **Measurements**, summed over a case's runs (resumes included): wall
  time, time to first text token, model steps (a resume's answer-only
  step counted apart), tool calls by name, tokens from the closing
  events' `usage`, the outcome (`succeeded`, `failed: <code>` —
  `max_steps` is one — `refused: <code>`, `timeout`, …). Tokens are shown
  as `≥N` when a run reported none — **a paused run reports no usage**
  (the `Interrupted` outcome carries none), nor does a cancelled one — and
  as `n/a` when a run reported output without input: the `deep` agent
  reads usage only from `message_delta` (langchain-anthropic #42045), so a
  provider that sends input tokens only in `message_start` shows 0. The
  usage includes each turn's follow-up-suggestion call on the default
  model.
- **Cost** only from a price map you supply (`--prices`, JSON, US$ per
  million tokens per model: `{"<model>": {"input": …, "output": …,
  "cachedInput"?: …, "cacheWriteInput"?: …}}`, keyed by the usage row's
  model or the catalog id; `report.py` documents it). The catalog has no
  prices and the script assumes none.
- **Tests** (`tests/test_harness_eval.py`: the SSE parser, the fold over
  the recorded run streams, the measurements, the task file, the HTTP
  driver over a fake agent-py; `tests/test_harness_eval_stub.py`: end to
  end against agent-py on the stub harness, every agent) spend nothing
  and run in `bun run check:agent-py`.

## Background tasks (wave 5c)

The rules the executor and migration 0045 keep (decisions Q55–Q60 of
`docs/PLAN-frontend-backend-split.md`; 0045 must be applied before this
service is deployed, with no older agent-py still running):

- **Success is never faked.** No key, no model (a schedule without one
  fails with "no model") or no messages fails the task, on start,
  continue, respond, resume and fan-in, before any tool runs. An
  attachment the model can't take fails it too.
- **One result per call** (`tool_turn.py`). Ungated calls run once and
  their results are checkpointed (`tool_ledger.py`); gated calls, a gated
  `spawnSubagent` too, are asked one after another; spawns fan out last;
  only then is the model called again. Start, continue, respond and a
  runs resume share that loop (`executor._drive`).
- **One effect per approval.** An answer is applied durably before any
  side effect — a respond by claiming the question, a resume by
  `answers_applied_at` — and a doubtful crash counts as applied. A tool
  that was cut off is reported "outcome unknown", never re-run.
- **Terminal is final.** Pause, yield, spawn and settle are each one
  transaction with their log entries, refused for an ended run; a run
  cancelled under the worker stops at its next write or step. A tool
  already started when the cancel lands can't be recalled.
- **One lock order**: conversation key share → the user's task lock →
  task rows → job row (`fence.py` takes it for every worker write).

`bun run test:db` pins all of it on a real Postgres
(`tests/test_task_*_pg.py`; the fault sweeps in
`tests/test_task_sweeps_pg.py`).

## Code interpreter (`runCode`, wave 8)

`runCode` runs model-written Python (or Node) in a microVM with no
network, through [microsandbox](https://github.com/superradcompany/microsandbox)'s
Python SDK embedded in this process — the port of Next's
`lib/server/code-sandbox/`, decided in
[`docs/TRIAL-code-interpreter-on-agent-py.md`](../../docs/TRIAL-code-interpreter-on-agent-py.md).
A run offers it when the `codeInterpreter` skill is on; its charts, tables,
stdout and `/tmp/outputs` files reach the user as `tool_image` (mode
`code`), `code_result` and `tool_file` parts, and a task's result lists
them (`RunResult.images` / `codeResults` / `files`). The model reads the
output and a count, never the bytes.

**It registers only where a startup check passes** (`code_sandbox/select.py`):
`CODE_SANDBOX_ENABLED` (or `CODE_SANDBOX_BASE_URL`) set, the SDK installed,
and either a host that boots microVMs — Linux with read/write `/dev/kvm`,
or macOS on arm64 — or `MSB_BACKEND=remote` with `MSB_API_KEY`. Anywhere
else the tool is simply absent (no mock), and the reason is logged once.

- **Install:** the SDK is an optional extra pinned to `microsandbox==0.8.2`
  (Q95): `uv sync --extra sandbox`, or build the image with
  `--build-arg AGENT_PY_EXTRAS="deep sandbox"` (the default `deep` kept).
  The dev group includes it.
- **`MSB_HOME`:** give agent-py its own (Next's Node SDK is 0.5.7 and keeps
  its own), and keep it **short** — the runtime's Unix socket paths derive
  from it and must stay under 104 bytes (`~/.msb-py` works; a deep temp
  directory doesn't). The first run pulls the image
  (`CODE_SANDBOX_PYTHON_IMAGE`, default `jupyter/scipy-notebook`, several
  GB; `docker/runcode-python.Dockerfile` builds a ~550 MB one).
- **Docker on a KVM host:** pass the device through and let the `agent`
  user use it —
  ```yaml
  agent-py:
    build: { args: { AGENT_PY_EXTRAS: "deep sandbox" } }
    devices: ["/dev/kvm:/dev/kvm"]
    group_add: ["${KVM_GID}"]   # stat -c %g /dev/kvm
    environment: { CODE_SANDBOX_ENABLED: "1", MSB_HOME: /msb }
    volumes: ["msb-data:/msb"]
  ```
  Docker Desktop on a Mac has no `/dev/kvm`: run agent-py on the host
  (`uv run uvicorn …`) to use the sandbox there.
- **Files:** `forwardedProps.sandboxFiles` names what the model may mount at
  `/mnt/files/<name>`. A cloud file goes by id and is read only if it is
  the caller's (`file_storage.download_user_file`: the row under RLS, its
  `user_id`, a Storage path in the caller's folder). Inline bytes are for
  local files on interactive runs; a background run refuses them (Q93).
- **Limits:** the `CODE_SANDBOX_*` settings, with Next's names and
  defaults (timeout 30 s, 512 MiB, 1 CPU, 2 VMs at once per process, 10
  files / 20 MB mounted, 20 files / 10 MB read back). Interactive calls
  take one unit of the per-IP web-tool budget, as on Next.

## Editor AI (`/v1/ai/command`, `/v1/ai/complete`, wave 9)

The rich-text editor's AI — Plate's AI menu and its ghost-text
completion — ported from the Next routes (`app/api/ai/command/handler.ts`,
`app/api/ai/complete/route.ts`; Phase 4, Q101–Q105). Plain streaming
endpoints in the formats Plate reads: the AI SDK UI message stream (v1,
`x-vercel-ai-ui-message-stream: v1`) and a text stream.

- **The browser renders the document.** The body carries
  `document: EditorAiDocument` — the selection's markdown, the edit kind
  and context, the blocks with their ids — built by
  `apps/web/components/editor/ai/editor-ai-document.ts`; agent-py never sees a
  Plate value.
- **The prompts** are `editor_ai/prompts.py`, first a byte-for-byte
  port of the TypeScript prompts (including the npm `dedent` 1.0.0
  algorithm, `editor_ai/js_text.py`), pinned by
  `tests/fixtures/editor_ai_parity.json`; text streams through
  `editor_ai/markdown_joiner.py`.
- **The model calls.** Without a `toolName`, one forced `json` tool call
  classifies the instruction (`data-toolName` opens the stream); comments
  and table-cell edits are a forced `json` tool call whose
  `{"elements": [...]}` input streams out one `data-comment` /
  `data-table` part per finished element (`editor_ai/elements.py`).
  `tests/test_editor_ai_route.py` replays the streams recorded from the
  former Next route (`tests/fixtures/editor_ai_streams.json`): same
  prompts, same parts, minus the route's `tool-*` parts (the client
  ignores them).
- **Gates.** A bad bearer is 401; an anonymous caller is refused under
  `REQUIRE_AUTH_FOR_AI` and its commands share the runs' anonymous per-IP
  windows (`RUNS_ANONYMOUS_RATE_PER_MINUTE`, `RUNS_ANONYMOUS_DAILY_BUDGET`);
  every completion is limited to 60 a minute per IP. Models: the
  catalog (`400 unknown_model`), absent → `AGENT_DEFAULT_MODEL`; the tool
  choice and the comment / table elements are forced tool calls, so a
  model without `supportsStructuredOutput` hands them to the default. No
  provider for the model → `503 auth`. A model that thinks unprompted
  (`thinksUnprompted`) gets room for it in ghost text. Body caps 32 MiB /
  256 KiB.

The TypeScript prompts, routes and fixture generators were deleted in
wave 13 (Q141): the two fixtures are frozen golden files, each naming the
commit it was generated at, and these prompts are the source of truth.
Change a prompt here and update its golden file in the same commit.

## Signed-out calls (wave 12, Q123/Q134)

The non-chat endpoints a signed-out browser uses take an optional caller
(`caller.py`, `optional_caller`): a bearer is verified as everywhere (a bad
or non-Bearer one is `401 auth`, never anonymous); without one the caller
is anonymous, keyed by client IP (`rate_limit_key`, as anonymous runs), and
refused `401 auth_required` under `REQUIRE_AUTH_FOR_AI`. Anonymous callers
get the Next routes' per-IP limits (`429 rate_limit` + `Retry-After`);
signed-in limits are each route's own, unchanged.

| Endpoint | Anonymous | Under `REQUIRE_AUTH_FOR_AI` |
|---|---|---|
| `POST /v1/url/fetch` | 30 / min per IP | refused |
| `POST /v1/summarize` | no rate limit (the Next route has none); the response cache, scoped per caller (user, else a hash of the IP) | refused |
| `POST /v1/extract` | 60 / min per IP; the vision pass 10 / min per IP (every caller) | **served**, without the vision pass |
| `POST /v1/extract-table` | no rate limit (as the Next route) | refused |
| `POST /v1/mcp/{id}/{action}` | **only on a deploy without accounts** (no token can be verified) — elsewhere `401 auth_required`, as Next's route: never an anonymous open relay. 120 / min per IP; local credentials (`X-MCP-Credentials`) only — never a cloud-mode lookup | refused |
| `POST /v1/embed` | 30 / min per IP; answers `200 skipped / not_signed_in` (nothing to index without a user) | refused |

Still signed-in only (account-bound): `/v1/share` (create / revoke),
`/v1/tasks/schedules*`, `/v1/memory/extract`, `/v1/images/refresh-url`,
`/v1/files/refresh-url`, `/v1/mcp/server`, background runs.

**Caches** (`response_cache.py`, a port of `lib/server/cache/`): summaries
by exact key plus an embedding near match (`file`, title-less
`project-breakdown`; needs an embedder), scoped per caller; extractions by
file content and effective vision mode. In memory: 1 h, 500 entries,
~64 MB.

**The PDF vision pass** (`extraction_vision.py`, a port of
`lib/server/extraction/`): a low-yield or table-dense PDF is rendered
(pypdfium2, ≤ 30 pages) and each page transcribed to markdown by
`VISION_MODEL` (or the first `supportsVision` catalog model served here),
merged into `text` / `fullText`. The `vision` form field forces it on /
off. Best effort: no model, the budget spent or any failure → text only,
and that degraded result is not cached.

## Models and providers (wave 10)

Every `config/models.json` model runs here when a provider for it is
configured (`model_routes.py`). agent-py speaks Anthropic's Messages API
to all of them: the providers in `config/providers.json` (the file Next
reads) each have an Anthropic-format endpoint — the Vercel AI Gateway
(`https://ai-gateway.vercel.sh/v1/messages`), OpenRouter
(`/api/v1/messages`), Ollama ≥ 0.14 (`/v1/messages`), Minimax
(`…/anthropic`) and DeepSeek (`https://api.deepseek.com/anthropic`). A model takes its catalog `routes` in order, the first
whose provider has its key; an `anthropic/*` model takes Anthropic itself
first when `ANTHROPIC_API_KEY` is set. One SDK client per provider, with
explicit credentials — a Gateway or OpenRouter client never carries the
Anthropic key. `GET /v1/models` lists what runs (public).

| Provider | Variables | Checked live (wave 10) |
|---|---|---|
| Anthropic | `ANTHROPIC_API_KEY` (+ `ANTHROPIC_BASE_URL`) | yes — the Q65 smoke |
| Minimax | `MINIMAX_CN_API_KEY` + `MINIMAX_CN_BASE_URL` (e.g. `https://api.minimaxi.com/anthropic/v1`) | yes — M3.1 Flash: stream, tools, thinking, an image, a tool round trip, a task, ghost text |
| DeepSeek | `DEEPSEEK_API_KEY` | **no** — no key; built from DeepSeek's Anthropic-API guide, checked with real-SDK wire tests only |
| AI Gateway | `AI_GATEWAY_API_KEY` | **no** — no key; recorded fixtures only. The Gateway documents `/v1/messages` with Anthropic models; whether it takes the others there is unverified |
| OpenRouter | `OPENROUTER_API_KEY` | **no** — and whether it honours the `models` fallback list is unverified |
| Ollama | `OLLAMA_BASE_URL` (+ `OLLAMA_API_KEY`) | on the real stack's scripted server only |

With **no** provider configured `GET /v1/models` lists nothing, and the
browser then says "No model provider is configured on this deploy" in the
model picker and the chat and refuses to send (wave 12, Q131) — set one of
the variables above.

`scripts/probe_providers.py` makes one real call per model with a key in
`services/agent-py/.env` (stream, a tool call, thinking where flagged, an image
where flagged) — run it after adding a provider or a model.

A provider whose URL is plain http, loopback or private is skipped with a
warning unless it is `allowInsecureBaseUrl` (Ollama), as Next's
`isSafeBaseUrl` does. Catalog flags agent-py reads: `supportsStructuredOutput`
(forced tool calls; otherwise the default model does them — Minimax answers
a forced `tool_choice` in text), `supportsReasoningEffort` (thinking),
`supportsTools: false` (chat only, never a task), `thinksUnprompted` (room
for the thinking in ghost text).

Every provider's stream must say it's done: a `message_stop`, or a
`message_delta` carrying a stop reason (H28 — a provider that leaves out
only the terminator still finished). One that ends with neither is
incomplete (DeepSeek documents it; a dropped connection looks the same
to the SDK) and fails the step, chat or task, rather than settling as an
answer or running a tool call from it. Send one test chat through a
provider when you first add its key. A call's usage is
its final `message_delta`'s counts, field by field over
`message_start`'s (DeepSeek sends them only there). Thinking blocks go
back unchanged while a tool-use turn continues, with or without a
signature; a user turn's `tool_result` blocks always come first.

DeepSeek's endpoint (its guide, `api-docs.deepseek.com/guides/anthropic_api`):
images on `deepseek-flash` only (`deepseek-v4-pro` replaces them with
"[Unsupported Image]"), `thinking` enabled / disabled (`budget_tokens`
ignored), a forced `tool_choice` refused in thinking mode (so no
`supportsStructuredOutput`), `cache_control` and
`disable_parallel_tool_use` ignored.


## The Claude SDK agent

`RUNS_AGENTS=native,claude-sdk` offers the **Claude Agent SDK** agent
(`runs/claude_sdk_harness.py`, harness trials wave 6,
`docs/PLAN-harness-trials.md`) on the catalog models that list it
(`config/models.json` `agents`). Interactive runs only (H3). Each run
drives one Claude Code CLI session — the binary `claude-agent-sdk`
bundles (the `claude-sdk` extra, pinned exactly: `0.2.189`, CLI
`2.1.332`; ~170 MB wheel, ~370 MB unpacked) — with agent-py's own tools
and the same events as the native harness.

- **Install (H11).** The `claude-sdk` extra is **opt-in in the image**:
  the default build (`AGENT_PY_EXTRAS="deep"`) leaves it out, because
  its bundled CLI (~367 MB) nearly doubles the image (~670 MB → ~1.24 GB). Build
  with it:
  `docker build -f services/agent-py/Dockerfile --build-arg AGENT_PY_EXTRAS="deep claude-sdk" .`
  (space- or comma-separated; compose: `build: { args: { AGENT_PY_EXTRAS: "deep claude-sdk" } }`).
  On the host: `uv sync --extra claude-sdk` (the dev group has it).
  Listing `claude-sdk` in `RUNS_AGENTS` without the SDK installed stops
  the service at boot with that hint.
- **Input (H30).** Each run is a fresh CLI session: the browser owns the
  history, so the chat's earlier history goes to the model as one block
  at the start of the user message (images and documents kept as
  blocks). Accepted for the trial; wave 7's evaluation shows whether it
  matters.

- **Lockdown (H25).** A fresh temp directory per run (`cwd`, `HOME`,
  `CLAUDE_CONFIG_DIR`), removed when it ends; no built-in tools (only
  ours reach the model), no settings / CLAUDE.md / skills discovery,
  bundled skills, auto memory, telemetry, error reporting, the updater
  and the CLI's non-essential traffic off. The session's environment is
  built explicitly: every variable of agent-py's own is blanked except
  `PATH`, locale, temp-dir, CA and proxy ones, so no host credential
  reaches the CLI — only the run's provider key. At start the CLI still
  fetches its policy limits from the provider's base URL with that key.
- **Models.** The run's provider (`model_routes.py`) via the CLI's own
  variables: Anthropic with `ANTHROPIC_API_KEY`; any other
  Anthropic-format provider (Gateway, OpenRouter, Minimax, DeepSeek,
  Ollama) with `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`; every model
  variable names the provider's model id. Thinking follows the chat's
  reasoning effort (off unless asked).
- **Tools (H4).** Skills, `askUser` / `renderUI`, MCP, memory and client
  tools, as in-process SDK tools (all `readOnlyHint`, so a batch runs in
  parallel). Approvals, `askUser`, `renderUI` and client tools pause the
  run (`Interrupted`) after the batch's other calls finish; attachments
  and thinking work. A background run or a message part that is not
  text / image / document fails `unsupported`.
- **Resume (H23, H31).** The checkpoint is the CLI's transcript. Every answer
  is worked out first (an approved tool runs once); every pending call
  but the last is answered inside the transcript and the session resumes
  exactly; when the transcript isn't as expected, the answers go to the
  model as a user message instead. The transcript is the CLI's
  undocumented format, so the SDK is pinned and
  `tests/test_claude_sdk_transcript.py` replays a recorded one;
  `tests/test_claude_sdk_live.py` (`CLAUDE_SDK_LIVE=1`) checks it against
  the real CLI — re-record its fixture when the pin moves.
- **Cost.** ~220 MB RSS and ~0.5 s startup per live session;
  `CLAUDE_SDK_MAX_SESSIONS` (default 4) caps them (`503 harness_busy`).

## Configuration

| Env var | Required? | What it does |
|---|---|---|
| `SUPABASE_JWT_SECRET` | For HS256 tokens | The legacy JWT secret from your Supabase project's API settings; verifies HS256 access tokens. |
| `SUPABASE_JWKS_URL` | No | The public keys for ES256 / RS256 access tokens (Supabase's asymmetric signing keys). Empty → `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`. Cached 10 min; an unknown `kid` re-reads it at most every 30 s; unreadable with nothing cached → 503. A token is checked with the key its `alg` names and nothing else (`none` and other algorithms → 401). With neither this nor the secret, every protected endpoint returns 503. |
| `SUPABASE_DB_URL` | Yes to enable the poller | Direct Postgres connection string. Must be the **direct** connection (`db.<project>.supabase.co:5432`), NOT the pooler (`*.pooler.supabase.com:6543`) — `FOR UPDATE SKIP LOCKED` needs an open transaction. Empty → poller no-ops. |
| `WORKER_DRY_RUN` | No | Default `true` (claim + log + release only). Set `false` in every deployment that should run tasks — agent-py is the only executor. |
| `POLL_INTERVAL_SECONDS` | No | Default `5.0`. |
| `WORKER_STUB_MODEL` | No | **Tests only.** Default off. `true` executes background tasks on a model-free stub that answers canned text. Strict (`true` / `false` / empty; anything else fails boot). Off, a task without a key, model or messages fails — nothing falls back to the stub. |
| `JOB_LEASE_SECONDS` | No | Default `120`. Lease a claim holds on a `run_jobs` row (`lease_expires_at`, migration 0032). A job whose worker died is reclaimed once it lapses (or reaped as failed, with its task, once `max_attempts` is spent). |
| `JOB_HEARTBEAT_SECONDS` | No | Default `30` (clamped to a third of the lease). How often an executing job extends its lease. |
| `SHUTDOWN_GRACE_SECONDS` | No | Default `8`. On shutdown the in-flight job may finish within this window; after it, the job is cancelled and handed back (lease expired on the spot) for the next worker. Keep it under the container stop timeout (Docker's default is 10 s). The stop starts on SIGTERM itself (the server's signal handler is chained), not after uvicorn has drained open SSE streams; the image also runs uvicorn with `--timeout-graceful-shutdown 8` so the lifespan (which closes the DB pool) isn't held past the stop timeout by a chat stream. `/readyz` reports `poller_alive` / `poller_last_tick_age_seconds` and turns `status: degraded` if the loop died. |
| `SCHEDULER_ENABLED` | No | Unset: follows the worker (Q130) — on where the worker runs tasks (`WORKER_DRY_RUN=false`) with `SUPABASE_DB_URL` set, off otherwise. An explicit `true` / `false` wins (`false` keeps it off beside a live worker); empty counts as unset. Runs the schedule dispatcher loop (`scheduler.py`) in this process: the only thing that fires due `task_schedules` rows since wave 13 deleted the Vercel Cron. Needs `SUPABASE_DB_URL`. Safe on several replicas — see [Scheduled tasks](#scheduled-tasks). `/readyz` reports `scheduler_alive` / `scheduler_last_tick_age_seconds` and turns `status: degraded` if the loop died. |
| `SCHEDULER_INTERVAL_SECONDS` | No | Default `60` (the former Vercel Cron's cadence). Seconds between dispatcher ticks. |
| `VISION_MODEL` | No | The catalog model `/v1/extract`'s PDF vision pass uses when it is flagged `supportsVision` and served here; else the first such model; none → no vision pass. |
| `REQUIRE_AUTH_FOR_AI` | No | Default off. `true` / `1` (with `SUPABASE_JWT_SECRET` or a JWKS URL set) refuses anonymous runs with `401 auth_required`, and anonymous calls to the signed-out endpoints ([Signed-out calls](#signed-out-calls-wave-12-q123q134); `/v1/extract` is served without its vision pass). Strict values (`true` / `false` / `1` / `0`); anything else fails anonymous starts with 500 — never silently open. |
| `CLAUDE_SDK_MAX_SESSIONS` | No | Default `4` (H16/H24). How many `claude-sdk` runs this process runs at once — each is a Claude Code CLI subprocess (~220 MB RSS, ~0.5 s to start). A start past it answers `503 harness_busy` before anything is created (a resume too); the slot frees when the run ends. |
| `RUNS_CHECKPOINT_MAX_BYTES` | No | Default `10485760` (10 MiB; at least `1024`). The most a trial agent may store as a paused turn's state (`runs.checkpoint`, as JSON; harness trials H19). Past it the run fails `checkpoint_too_large` instead of pausing. The `deep` agent's is its LangGraph thread (the whole turn, attachments included); the `claude-sdk` agent's the CLI's transcript (~13–20 KB for one short turn, ~8–12 KB more per turn). |
| `RUNS_STUB_HARNESS` | No | Default `false` (runs use the native harness and `ANTHROPIC_API_KEY`; without a key every run fails `unavailable`). `true` runs every run on the model-free stub (`runs/stub_harness.py`, steered by `forwardedProps.conformance`) — for the contract conformance suite only. |
| `RUNS_AGENTS` | No | Default `native`. Comma-separated agent ids this deploy offers (harness trials, H13); a run picks one with `forwardedProps.agent` (absent = `native`, the native harness, which is always offered). `standard`, the native agent's id before H38, is accepted as an alias of `native` (logged once at startup as `runs.agent_alias`; no need to edit an existing `.env`). An agent is served only when it is listed here **and** implemented (`runs/agents.py`): `deep` is LangChain deepagents ([The `deep` agent](#the-deep-agent-harness-trials)), served when the `deep` extra is installed (the default image has it; without it the service boots without `deep` and logs `runs.agent_not_installed`); `claude-sdk` is the Claude Agent SDK ([The Claude SDK agent](#the-claude-sdk-agent)), served when the `claude-sdk` extra is installed — the default image leaves it out (H11), so build with `--build-arg AGENT_PY_EXTRAS="deep claude-sdk"`; listing it without the SDK installed stops the service at boot, saying so; `stub-alt` is a test agent (a second stub, `Stub-alt reply to: …`) that exists only under `RUNS_STUB_HARNESS=true`, where `deep` runs its real graph over a model-free transport (`Deep stub reply to: …`). Which models offer an agent is each catalog model's `agents` (`config/models.json`; `stub-alt` is offered for every model). `GET /v1/models` lists each model's agents; a run naming one outside its model's list is `400 agent_unavailable`, an unknown id `400 unknown_agent`, and any agent but `native` on a background run `400 agent_interactive_only`. An id outside `native` (or `standard`) / `deep` / `claude-sdk` / `stub-alt` stops the service at boot. |
| `DEEP_DEFAULT_MAX_STEPS` | No | Default `20` (1 to 50). The `deep` agent's model-call budget when the request sets no `maxSteps`; planning and sub-agents spend it too (harness trials H32). |
| `DEEP_MAX_PARALLEL_SUBAGENTS` | No | Default `3` (1 to 10). How many sub-agents (`task` calls) one `deep` model turn may start; later ones get an error result asking the model to wait (H32). |
| `RUNS_LEASE_SECONDS` / `RUNS_HEARTBEAT_SECONDS` | No | Defaults `60` / `5`. An executing interactive run's lease and how often it is extended (also the latency of a cancel served by another replica). |
| `RUNS_REAPER_INTERVAL_SECONDS` | No | Default `15`. Runs maintenance loop: reap lapsed interactive runs, drop expired in-memory runs and their logs (the Postgres retention sweep runs every 10 min regardless). |
| `RUNS_MEMORY_TTL_SECONDS` / `RUNS_MEMORY_MAX_RUNS` | No | Defaults `900` / `2000`. How long an in-memory run is kept after it ends; how many runs memory holds at once (past it, starts answer 503). |
| `RUNS_RATE_PER_MINUTE` | No | Default `30`. Run starts per client IP per minute, every caller. |
| `RUNS_ANONYMOUS_RATE_PER_MINUTE` / `RUNS_ANONYMOUS_DAILY_BUDGET` / `RUNS_ANONYMOUS_MAX_CONCURRENT` | No | Defaults `10` / `200` / `3`. Anonymous starts per IP per minute, per rolling 24 h, and live anonymous runs per IP. |
| `RUNS_RECONCILE_ENABLED` / `RUNS_RECONCILE_INTERVAL_SECONDS` | No | Defaults `true` / `60`. With `SUPABASE_DB_URL`: the no-worker reconciler (`runs/reconcile.py`) fails a background task still `queued`, never picked up, after `TASK_NO_WORKER_TIMEOUT_MINUTES` — while no worker ran anything in that window — with `no_worker` (the only reconciler since wave 13 deleted Next's `/api/tasks/sweep`, Q132). Safe on several replicas. |
| `TASK_NO_WORKER_TIMEOUT_MINUTES` | No | Default `10`. A positive number of minutes, else 10. |
| `DB_POOL_MAX_SIZE` | No | Default `10` (was a fixed 4). Postgres connections shared by the worker, the scheduler, the reconciler and every runs request; an idle runs stream polls about twice a second (a log read and a row read), backing off from every 250 ms once its log goes quiet. |
| `MINIMAX_IMAGE_RATE_LIMIT_PER_MINUTE` | No | Default `5`. Per-IP `generateImage` calls per minute on interactive runs (signed in or not, keyed on the client IP), refused with the Next route's text past it. Not a positive number → `5`, floored, capped at `60`. |
| `WEB_TOOL_RATE_LIMIT_PER_MINUTE` | No | Default `20`. Per-IP webSearch + webFetch + searchFiles calls per minute on interactive runs, one shared window. |
| `SUPABASE_URL` | No (reported by `/readyz`) | Phase 2 will use it for things beyond what `SUPABASE_DB_URL` already gives us. |
| `SERVICE_PORT` | No | Default 8000. |
| `CORS_ALLOWED_ORIGINS` | No | Default empty (no CORS). Comma-separated exact origins allowed to call the API from a browser on another origin, e.g. `http://localhost:3000` when Next calls agent-py on `:8000`. Not needed behind the same-origin proxy. `*` and non-origin values are ignored; credentialed CORS is never enabled (auth is a bearer JWT). |
| `TRUSTED_PROXY_HOPS` | No | Default `1`. How many reverse proxies in front of the service append to `X-Forwarded-For`; the rate-limit key is the entry this many places from the right. `0` ignores the header and keys on the socket peer. Pinned to `1` in `docker-compose.yml` (one Caddy hop). |
| `CLIENT_IP_HEADER` | No | Empty by default. A single-value header a trusted edge overwrites with the client IP (e.g. `cf-connecting-ip`); wins over `X-Forwarded-For` when present. Only set it if the edge overwrites it. Cleared in `docker-compose.yml`. |
| `EMBEDDINGS_BASE_URL` | No | OpenAI-compatible embedder for `/v1/embed` (`<base>/embeddings`, e.g. `http://localhost:11434/v1`). Neither this nor `OLLAMA_BASE_URL` set → embedding is off (`/v1/embed` answers `skipped / not_configured`). Operator config, so it is called without the SSRF guard (a localhost Ollama works). |
| `EMBEDDINGS_API_KEY` | No | Bearer key for `EMBEDDINGS_BASE_URL`; empty → `OLLAMA_API_KEY` → a placeholder (Ollama ignores auth). |
| `EMBEDDINGS_MODEL` | No | Default `nomic-embed-text` (768-dim, matching `file_sections.embedding vector(768)`). |
| `OLLAMA_BASE_URL` / `OLLAMA_API_KEY` | No | The `ollama/*` models (Ollama ≥ 0.14, its Anthropic-format endpoint), and the fallback embedder when `EMBEDDINGS_BASE_URL` is unset. |
| `MEMORY_EXTRACT_MODEL` | No | Catalog id for `/v1/memory/extract`. Used when it is a `supportsStructuredOutput` model a provider serves here; otherwise (or empty) `AGENT_DEFAULT_MODEL`. Without a provider for the model extraction is skipped (still `{ok: true}`). |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_BASE_URL` | For Anthropic directly | `anthropic/*` models go to Anthropic with this key (Q115). An empty `ANTHROPIC_BASE_URL` means Anthropic's own API. |
| `AI_GATEWAY_API_KEY` | No | The Vercel AI Gateway: the catalog's `gateway` routes (OpenAI, Google, MiniMax M2.7; DeepSeek without `DEEPSEEK_API_KEY`; `anthropic/*` without `ANTHROPIC_API_KEY`). |
| `DEEPSEEK_API_KEY` | No | DeepSeek's Anthropic-format endpoint (`https://api.deepseek.com/anthropic`, sent as `x-api-key`): the `deepseek/*` models, before the Gateway (`deepseek-flash`, `deepseek-v4-pro`). |
| `OPENROUTER_API_KEY` | No | OpenRouter: the `openrouter/*` models. |
| `MINIMAX_CN_API_KEY` + `MINIMAX_CN_BASE_URL` | No | Minimax's Anthropic-format endpoint: MiniMax M3.1 Flash and M3, the only models it serves (and `generateImage`). Both are needed for chat. |
| `MCP_ALLOW_PRIVATE_HOSTS` | No | Default off. `true` lets MCP traffic — the `/v1/mcp/*` proxy and save check, cloud and local MCP tools on runs — reach loopback / RFC 1918 / `.local`-style hosts (a dev MCP server on `localhost`), checked again at connect time. Link-local and cloud-metadata addresses (169.254.0.0/16, fe80::/10, `metadata.google.internal`, …) stay blocked; bookmarks and `webFetch` stay public-only. Next.js semantics: only the exact value `true` enables it; any value other than `true` / `false` / empty stops the service at boot. Never enable on a shared deployment. |
| `MCP_ENCRYPTION_KEY` | For cloud-mode MCP | Encrypts / decrypts cloud-mode MCP credentials (`openssl rand -base64 32`); never persisted. Rotating it invalidates stored credentials. |

The settings live in `services/agent-py/.env` (copy
`services/agent-py/.env.example`). agent-py finds that file from its own
package, wherever it is started from; `AGENT_PY_ENV_FILE` names another
file, and an empty value reads none. The web app has its own
`apps/web/.env` with only `NEXT_PUBLIC_*` and `CSP_MODE` (Q143, Q154), so
a value both need is kept by each (`SUPABASE_URL` here,
`NEXT_PUBLIC_SUPABASE_URL` there). The repo-root `.env` / `.env.local` is
no longer read, and the service refuses to start while one exists:
`bun run env:split` moves it into the two files (Q155).

## Scheduled tasks

Recurring runs live in `task_schedules` (a task spec + a cron expression
+ an IANA timezone). agent-py serves their CRUD at
`/v1/tasks/schedules[/{id}]` (`routers/schedules.py`, the contract's
`schedules` tag) and can run the dispatcher that fires them
(`scheduler.py` → `schedules.dispatch_due_schedules`), which replaced
the Vercel Cron that called Next's `/api/tasks/jobs/tick` every minute
(`docs/PLAN-frontend-backend-split.md`, Q9; the cron, the route and
`vercel.json` were deleted in wave 13, Q130).

- **CRUD runs as the caller.** Each query runs in a transaction after
  `SET LOCAL ROLE authenticated` + `request.jwt.claims`
  (`store._set_user_context`), so RLS, 0031's workspace-ownership check
  (→ 403), and 0035's column grants and guard trigger (coarse cron floor,
  20 enabled schedules per user → 409 `limit_reached`) apply.
- **Same cron semantics as the TS side.** `cron.py` is a port of
  cron-parser 5.5.0 + the luxon date math it uses — DST quirks
  included — because both backends write and fire the same rows.
  `tests/test_cron_parity.py` replays ~1950 cases computed by the TS
  functions (`lib/server/agent/schedules.parity.test.ts`, which fails if
  the committed fixture drifts from cron-parser). Not comparable, by
  nature: `H` (hashed) fields are random per parse on both sides; zones
  resolve through `zoneinfo` (tzdata, case-insensitive like ICU), so a
  name only ICU still knows (e.g. `US/Pacific-New`) is rejected here.
- **Same dispatch as the TS tick.** Up to 500 due rows (earliest
  `next_run_at` first), a fair batch of at most 50 fires per tick and 5
  per user, a 4-minute minimum gap since the last fire (deferred, not
  fired), invalid cron/timezone → the row is disabled, and every fire is
  claimed first with a guarded `UPDATE … WHERE next_run_at = <value
  read>`. A fire writes what `fireSchedule` writes — conversation
  (`Scheduled: <name>`), queued task + checkpoint, `status: queued`
  event, `start` job, `last_run_task_id` — in one transaction (the TS
  path writes them one by one, so a failure there can leave a partial
  run).

**On where the worker runs (Q130).** Since wave 12 the dispatcher is on
by default in every agent-py whose worker is live (`WORKER_DRY_RUN=false`
with `SUPABASE_DB_URL`): a deployment that runs tasks fires its schedules
too, with nothing to set. Look for `lifespan.scheduler.started`, then
`scheduler.fired` as schedules come due; `/readyz` shows
`scheduler_alive: true`. `SCHEDULER_ENABLED=false` turns it off (say, to
keep one dispatching replica of several — not needed for safety).

**Several dispatchers are safe.** The guarded claim lets exactly one
of them fire each occurrence (`tests/test_schedules_pg.py`: concurrent
agent-py dispatchers), so every replica whose worker is live may run
one. The Vercel Cron that did this before wave 12 — its `vercel.json`
entry, the `/api/tasks/jobs/tick` route and `CRON_SECRET` — was deleted
in wave 13 (Q130).

## Crash recovery and side-effecting tools

A reclaimed job resumes from the task's checkpoint behind a
`status: running` marker carrying `resumedFromSeq` (see `poller.
reclaim_decision`). Two guards keep a resume from repeating or skipping
work (`tool_ledger.py`):

- **Side-effecting tools never run twice.** Every MCP tool
  (`ToolDescriptor.side_effecting`) and every approval-gated tool is
  bracketed by an execution record in the checkpoint
  (`inflight_tools`), saved before it runs and again once its result is
  in. A reclaim that finds a tool started but unfinished does not re-run
  it: the model gets an "interrupted, outcome unknown" tool result and
  can verify or ask. Built-in tools are read-only and simply re-run.
- **Unanswered gated calls pause again.** A checkpoint saved on a
  suspend whose task never reached `paused` re-emits the approval /
  input request + `status: paused` and pauses the task.

## Phase 1 verification (production observation)

After Phase 1 deploys:

1. Watch the service logs for `lifespan.poller.started`. Confirms the
   pool opened and the loop is running.
2. With light task traffic, observe `poller.claimed` / `poller.released`
   pairs. Each claim is followed within ~milliseconds by a release.
3. Check `run_jobs` in Postgres — no rows stuck in `running` after
   the release (the release sets `status='queued'`, clears
   `started_at`).
4. (Historical: Phase 1 raced a TS worker, since removed — `attempts`
   ticked up for jobs Python claimed twice before it picked them up.)

## Who executes tasks — the opt-out flag

agent-py executes **every** user's tasks (`start`, `continue`,
`respond`) once `WORKER_DRY_RUN=false`. Nothing else does (agent-ts and
the Next.js task routes were deleted in wave 13). So the per-user flag
`auth.users.raw_app_meta_data->>'agent_backend'` is an **opt-out**
(`feature_flag.python_executes_for_user`):

| `agent_backend` | Python |
|---|---|
| absent / `null` / `'python'` | executes |
| anything else (`'off'`, `'none'`, `'ts'`, …) | releases the job — nothing runs it |
| lookup failed (DB blip) | releases; retried after the release backoff |

It is `app_metadata`, not `user_metadata`, on purpose: users can write
their own `user_metadata` via `supabase.auth.updateUser`, but only the
service role can write `app_metadata`.

```sql
-- opt a user out
UPDATE auth.users
SET raw_app_meta_data =
    COALESCE(raw_app_meta_data, '{}'::jsonb) || '{"agent_backend":"off"}'::jsonb
WHERE id = '<user-uuid>';

-- undo
UPDATE auth.users
SET raw_app_meta_data = raw_app_meta_data - 'agent_backend'
WHERE id = '<user-uuid>';
```

The poller reads the flag on every claim; no restart needed.

**Opted-out users.** Nothing else executes their jobs, so the poller
fails the job (fenced on the claim's attempts) and settles the task
failed with "Background tasks are disabled for this account…" instead
of releasing it — a release would be re-claimed forever.

**Safety net.** A task no worker ever starts (agent-py down or still in
dry-run) would otherwise sit `queued` forever: a dry-run release refunds
the claim's attempt, so its job always looks claimable. agent-py's
no-worker reconciler (`runs/reconcile.py`, `RUNS_RECONCILE_*`; it
replaced Next's `reconcileStaleRuns` and `/api/tasks/sweep`, deleted in
wave 13) fails a task that is still `queued`, has no event past its
`status: queued` marker, is older than
`TASK_NO_WORKER_TIMEOUT_MINUTES` (default 10), has no job under a live
lease, AND no worker has executed anything in that window
(`task_worker_active_within`, migration 0040) — with "No task worker
available…". A busy worker's backlog keeps waiting. A job claimed later
for a task that is already terminal is settled done without running.

## What ships next (Phase 2b)

The **real model + tools**: a step fn that calls the Anthropic SDK
(streaming + tool use), the tool registry shape, and at minimum the
`webFetch` tool. The runner control flow doesn't change — only the
default `make_step_fn` factory swaps. The dispatch path in the
poller stays exactly as it is today.
