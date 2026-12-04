# packages/contract

The **spec-first, language-neutral source of truth** for the HTTP
contract between the Hummingbird frontend and its backend
([`docs/PLAN-frontend-backend-split.md`](../../docs/PLAN-frontend-backend-split.md),
decisions Q11, Q13, Q19, Q22). Both sides generate their code from the
files here; nothing here is generated from code.

| Path | What |
|---|---|
| `openapi.yaml` | Hand-written **OpenAPI 3.1**: paths, request/response schemas, the shared `ApiError`, the bearer security scheme |
| `agui/1.0/schema.json` | The **AG-UI 1.0** JSON Schema, vendored byte-for-byte. Never edit — see [`agui/SOURCE.md`](agui/SOURCE.md) for the source URL, commit and SHA-256 |
| [`RUN_EVENTS.md`](RUN_EVENTS.md) | Normative: how the backend's internal run events map onto AG-UI events, run statuses, interrupts, streams (cursor, replay, gap) and log compaction |
| `redocly.yaml`, `.redocly.lint-ignore.yaml` | Lint config for `openapi.yaml` (Redocly `recommended`; exceptions need a reason) |
| `scripts/gen.sh` | The single codegen entry point (`--check` for CI) |
| `scripts/lint.ts` | Redocly lint/validation of `openapi.yaml` |
| `conformance/` | The conformance suite: HTTP cases run against any backend URL, checked against `openapi.yaml` |
| `tests/` | Offline tests: the spec compiles, fixtures are valid, the vendored AG-UI schema is unchanged |

There is no `package.json`: the package is files, not a workspace (the
root's workspaces are `apps/*`), and the tooling (`openapi-typescript`,
`@redocly/openapi-core`, `ajv`) is in the root `devDependencies` (Q151).

## Generated code

Each consumer holds its own generated code; this package holds only the
spec and the tooling. The frontend's lives in the web app, `apps/web/`.

| Output | Generator | Import as |
|---|---|---|
| `apps/web/lib/shared/contract/openapi.generated.ts` | [`openapi-typescript`](https://openapi-ts.dev) 7 (`--root-types`) | `import type { CitationTable, paths } from "@/shared/contract/openapi.generated"` — types only, isomorphic, so it is legal from `lib/client`, `lib/server` and `lib/shared` alike |
| `services/agent-py/src/agent_py/contract/models.py` | [`datamodel-code-generator`](https://koxudaxi.github.io/datamodel-code-generator/) (Pydantic v2), normalised with agent-py's ruff config | `from agent_py.contract import models` |

Both files start with a `DO NOT EDIT — generated from
packages/contract/openapi.yaml` header. Both generators are pinned by
the lockfiles (`bun.lock`, `services/agent-py/uv.lock`), so output is
byte-identical everywhere.

## Commands

```bash
bun run contract:gen          # regenerate both outputs from openapi.yaml
bun run contract:check        # lint openapi.yaml + fail if generated code is stale (CI)
bun run contract:lint         # lint only
bun test ./packages/contract  # offline tests (also part of `bun run test`)
```

`contract:gen` / `contract:check` need `uv` (for the Python generator)
and `cd services/agent-py && uv sync` once.

CI: the `contract` job in `.github/workflows/ci.yml` runs the lint, the
drift check and the offline tests. The suite's own typecheck and lint
ride on the root `tsc` / `eslint` in the `ci` job.

## Changing the contract

1. Edit `openapi.yaml`. Within `/v1` changes are **additive only** — a
   new optional field, a new operation, a new error `code`. Objects are
   left open (no `additionalProperties: false`) so a receiver ignores
   fields it does not know. A breaking change is a new `/v2` path
   alongside `/v1` (Q22). Bump `info.version`.
2. `bun run contract:gen` and commit the spec together with both
   generated files.
3. `bun run contract:check`, `bun run check`, `bun run check:agent-py`.
4. Give every new operation with a request body a fixture in
   `conformance/fixtures.ts` (a test fails until you do), and add
   conformance cases for anything the generic ones don't cover.
5. Implement it in the backend and run the conformance suite against it.

### Conventions

- `operationId` is camelCase and unique; it names the generated
  operation types and the conformance cases.
- Every `/v1` operation is bearer-secured (a Supabase user JWT); only
  the probes and the operations listed in `PUBLIC_V1_OPERATIONS`
  (`tests/spec.test.ts`, each with its reason — `getShare`, the
  anonymous share-link read, and `reportCspViolation`, which browsers
  post without credentials) are public (`security: []`). A test
  enforces this. Two narrower exceptions, also listed there with
  reasons: `startRun` also admits **no** credential (`security:
  [{bearerAuth: []}, {}]` — anonymous interactive runs), and the three
  operations on one run (`getRun`, `streamRunEvents`, `cancelRun`) also
  accept that run's `runToken` (`X-Run-Token` header) instead of a
  bearer token. A present but invalid credential is always 401, never
  read as anonymous.
- Error responses reference `components/schemas/ErrorResponse` through
  the shared `components/responses/*`.
- Field casing follows the wire as it already exists: the refresh-url
  bodies use `storage_path` (agent-py's convention), extract-table uses
  camelCase.

### Errors

`ApiError` (`{ code, message }`, open set of codes — see
`apps/web/lib/shared/api-errors.ts`) is the envelope the frontend reads, and the
only error body the contract allows: `ErrorResponse` is `ApiError`, and
validation failures (`components/responses/ValidationError`) answer
`ValidationErrorResponse` — an `ApiError` (`code: invalid_request`) with
the problems in an optional `issues: ValidationIssue[]`. Objects are
open, so a route may add fields beside `code` / `message` (e.g. `reason`,
`status`). The conformance suite checks every 4xx/5xx body against both
the documented schema and `ApiError` — there is no opt-out.

agent-py produces this envelope for every non-streaming error via the
exception handlers in `services/agent-py/src/agent_py/error_envelope.py`
(which also holds the status → `code` table for errors raised without an
explicit code). Status codes are unchanged; agent-py's request
validation still answers 422.

agent-py is the only backend (wave 13: agent-ts and the in-Next routes
were deleted, Q121/Q129) and the only one run against the suite; a
future backend starts fresh against it.

### AG-UI and the runs operations (Phase 2)

The runs operations (tag `runs`: `startRun`, `listRuns`, `getRun`,
`streamRunEvents`, `cancelRun`, and from 0.5.0 `answerRun` and
`markRunDelivered`) reference the vendored schema by JSON
pointer, relative to `openapi.yaml` — `RunAgentInput`, `Interrupt`, and
`Event` for the `text/event-stream` responses. How the backend's
internal events become AG-UI events, what each status means, the
stream cursor, `gap` + `MESSAGES_SNAPSHOT` and compaction are specified
in [`RUN_EVENTS.md`](RUN_EVENTS.md); the operation descriptions in
`openapi.yaml` carry the HTTP-level rules (idempotent `runId`,
`runToken`, errors).

Things worth knowing when changing them:

- **`RunAgentInput` is closed** (`unevaluatedProperties: false`), so
  nothing can be added at its top level — not even under `allOf`.
  `StartRunRequest` narrows it (UUID `threadId` / `runId`, a typed
  `forwardedProps`) and Hummingbird's run options, `mode` included, live
  in `forwardedProps` (`RunForwardedProps`, open). The narrowing uses a
  UUID `pattern`, not `format: uuid`, so the generated Pydantic subclass
  keeps AG-UI's `str` fields (mypy rejects a `UUID` override).
- **`state` carries one Hummingbird key** (0.4.0): `hummingbird.localMcp`,
  the local MCP servers' credentials (`LocalMcpCredentials`, Q45) —
  never `forwardedProps` or a header. AG-UI's `state` is untyped, so the
  schema is referenced by no operation (exempt from
  `no-unused-components`) and generated for both sides all the same.
  The backend never stores, logs or echoes it; a resume re-sends it
  (`RUN_EVENTS.md` § 4.3).
- **Anchors.** Every AG-UI definition carries a `$anchor`; Redocly's
  dereference inlines a definition everywhere it is used, so one schema
  can hold the same anchor twice, which Ajv rejects. `loadSpec()`
  strips `$anchor` after bundling (the refs are all resolved by then).
- **Generated code.** `openapi-typescript` inlines the referenced
  AG-UI types (the full `Event` union included); `datamodel-code-generator`
  emits the referenced AG-UI models (`RunAgentInput`, `Message` and its
  members, `Interrupt`, `ResumeEntry`, …) but not the SSE `Event` union
  — the backend's AG-UI encoder builds events as plain JSON objects.
- **Strictness.** The generated `RunAgentInput` model forbids extra
  keys, like the schema. That is right for conformance (validating a
  backend's output), but AG-UI's guidance is that receivers tolerate
  unknown fields: the frontend must never validate a stream with it,
  and the backend should decide deliberately whether a newer client's
  extra input field is a 422.
- The custom-event payload schemas (`RunGapEventValue`,
  `RunRewindEventValue`) are not referenced by any operation — they
  travel inside SSE frames — so `.redocly.lint-ignore.yaml` exempts
  them from `no-unused-components`.

### Planned operations (`x-planned`)

An operation can be specified before any backend implements it: it
carries `x-planned: <wave>` (none today: the runs operations carried
`wave-3b`, and `answerRun` / `markRunDelivered` `wave-6`, until agent-py
implemented them). The
conformance suite skips planned operations (`Operation.planned` in
`conformance/harness.ts`), so a backend is held to everything else with
`CONTRACT_SKIP_OPERATIONS` unset — "strict" conformance. Planned
operations still get the offline checks (schemas compile, fixtures
validate, security shape). `tests/spec.test.ts` keeps the planned set
in `PLANNED_OPERATIONS`, so implementing one is deliberate: delete the
marker **and** the entry, add its conformance cases, and run the suite.

### The Zod schemas

`apps/web/lib/shared/api-schemas.ts` (Zod) still validates responses in
`apps/web/lib/client/api-client.ts` (the Next routes that validated requests with
it were deleted in wave 13). Per Q19 they are retired as endpoints move
to the backend: a schema only a deleted Next route used goes, and the
client parses with
validators derived from this spec (e.g. Zod generated from
`openapi.yaml`, or Ajv over the generated JSON Schema) instead of
hand-written ones. Until then, a change to a `/v1` operation that
already has a Zod twin must update both — the conformance suite is what
catches a backend that drifted from the spec.

The old code-first pipeline (`bun run codegen:agent-types` → FastAPI's
`/openapi.json` → `apps/web/lib/shared/agent-py-types.generated.ts`) keeps
running unchanged until a later wave retires it in favour of this one.

## Conformance suite

`conformance/` drives HTTP against `CONTRACT_BASE_URL` and validates
every response — status and JSON body — against the operation in
`openapi.yaml`. It knows nothing about the implementation, so agent-py
and a future TypeScript backend (Q11) run exactly the same cases.

**Runner: `bun test` + Ajv (JSON Schema 2020-12).** OpenAPI 3.1 schemas
*are* 2020-12, so Ajv validates them directly (after Redocly inlines
the `$ref`s) with no translation layer. Bun is already the repo's test
runner and CI toolchain, the suite is typechecked and linted with the
rest of the repo, and it shares no code with any backend — which keeps
the "language-neutral" promise honest: the backend under test is just a
URL. (Schemathesis-style fuzzing can be layered on later;
it would not replace hand-written cases for auth and lifecycle.)

| Variable | Meaning |
|---|---|
| `CONTRACT_BASE_URL` | Backend origin, e.g. `http://localhost:8765`. Unset → every case is skipped (so `bun run test` stays offline) |
| `CONTRACT_AUTH_TOKEN` | Optional Supabase user JWT for cases that need a signed-in caller (`errors.test.ts`; skipped without it) |
| `CONTRACT_SKIP_OPERATIONS` | Comma-separated `operationId`s the backend does not implement yet |
| `CONTRACT_RUNS_STUB` | `1` when the backend runs agent runs on a **model-free stub harness** that honours `forwardedProps.conformance` (below; agent-py: `RUNS_STUB_HARNESS=true`). The `runs.test.ts` cases that start runs are skipped without it, so the suite never spends model budget |
| `CONTRACT_AUTH_TOKEN_2` | Optional JWT of a **second** user: foreign runs answer the same 404, are never listed, and a reused `runId` gets the same 409 |
| `CONTRACT_THREAD_ID` | Optional id of a synced conversation `CONTRACT_AUTH_TOKEN`'s user owns — the background `startRun` → 202 case (the contract has no operation that creates one) |
| `CONTRACT_COMPACTED_RUN_ID` | Optional id of a compacted run of that user — the `gap` + `MESSAGES_SNAPSHOT` replay case (compaction runs a retention window after a run ends, so the suite cannot produce one) |
| `CONTRACT_REQUIRE_AUTH_FOR_AI` | `1` when the backend runs with `REQUIRE_AUTH_FOR_AI` on: `anonymous.test.ts` then expects `401 auth_required` where it would be served (`extractFile` is still served) |

Cases today:

- `meta.test.ts` — `/healthz` and `/readyz` answer 200 with their
  documented bodies, without and with a bogus `Authorization` header.
- `auth.test.ts` — derived from the spec: every bearer-secured
  operation, called with a schema-valid body (`fixtures.ts`), refuses no
  token, a malformed token and a non-Bearer scheme with 401 and a
  documented error body. Needs no Supabase — only the backend's JWT
  secret configured (without it agent-py answers 503 and the case fails
  with a hint).
- `errors.test.ts` — with `CONTRACT_AUTH_TOKEN`: every secured operation
  with a request body, sent `{}`, answers 400/422 with an `ApiError`
  whose `code` is `invalid_request`. Any token the backend accepts works
  (agent-py: an HS256 JWT signed with its `SUPABASE_JWT_SECRET`, `role`
  `authenticated`, a UUID `sub`, `aud` `authenticated`, future `exp`).
- `share.test.ts` — the public `getShare`: an unknown token answers 404
  `not_found` with no token, and a bogus `Authorization` header is
  ignored rather than refused. Path parameters (`{token}`) are filled
  from `pathParams` in `fixtures.ts`.
- `security.test.ts` — the public CSP report intake: a well-formed
  report (`application/csp-report`, `application/reports+json`) → 204
  with an empty body; malformed JSON → 400 `invalid_request`, an
  unsupported media type → 415 `unsupported_content_type`, both with the
  standard `ApiError` body.
- `models.test.ts` — the public `listModels`: catalog ids in catalog
  order, the default among them, and each model's `agents` starting
  with `native` (`standard` before 0.11.0), no id twice (0.9.0).
- `anonymous.test.ts` — the signed-out non-chat calls (0.8.0, Q123/Q134):
  `extractFile`, `summarize`, `extractTable`, `fetchUrl`, `mcpProxy` and
  `embedFile` with no token are served, each on a probe that spends
  nothing (a text file; an unknown model → 400 `unknown_model`; an
  unparseable URL → 400 `invalid_url`; a link-local MCP endpoint → 400
  `invalid_server_url`; embed → 200 `skipped`). A multipart body
  (`extractFile`) is sent as form fields from its `fixtures.ts` entry.
- `runs.test.ts` — the runs operations beyond the generic cases; see
  "The runs cases" below. `harness.ts` has the SSE reader they use
  (`callSse`, `parseSse`): `assertConforms` checks JSON bodies only, so
  stream frames are checked by the case itself.

### Running it against agent-py

```bash
# terminal 1 — any non-empty secret makes agent-py verify (and reject) tokens;
# the stub harness answers runs without a model, and the raised limits keep
# the suite's burst of runs from one IP under the per-IP caps; an empty
# AGENT_PY_ENV_FILE keeps your services/agent-py/.env out of it
cd services/agent-py
AGENT_PY_ENV_FILE= SUPABASE_JWT_SECRET=conformance-local-secret-at-least-32-bytes \
RUNS_STUB_HARNESS=true RUNS_RATE_PER_MINUTE=1000 \
RUNS_ANONYMOUS_RATE_PER_MINUTE=1000 RUNS_ANONYMOUS_MAX_CONCURRENT=50 \
  uv run uvicorn agent_py.main:app --port 8765

# terminal 2 — tokens: HS256 JWTs signed with that secret (role
# `authenticated`, a UUID `sub`, aud `authenticated`, future `exp`)
CONTRACT_BASE_URL=http://localhost:8765 CONTRACT_RUNS_STUB=1 \
CONTRACT_AUTH_TOKEN=<jwt user 1> CONTRACT_AUTH_TOKEN_2=<jwt user 2> \
  bun run contract:conformance
```

Without `SUPABASE_DB_URL` agent-py keeps signed-in interactive runs in
memory and answers background starts `503 unavailable` (the background
case accepts that and stops there). With a database, the tokens' users
must exist in `auth.users`, and `CONTRACT_THREAD_ID` (a conversation of
user 1) enables the background 202 case; keep `WORKER_DRY_RUN` at its
default so no worker executes the background run the case creates (it
cancels it at the end).

An operation the backend has not implemented yet answers 404 and fails
with a hint; mark it `x-planned` in the spec (preferred — see above) or
skip it locally, e.g. `CONTRACT_SKIP_OPERATIONS=refreshFileUrl,extractTable`.
Strict conformance is the suite passing with `CONTRACT_SKIP_OPERATIONS`
unset, `CONTRACT_AUTH_TOKEN` and `CONTRACT_AUTH_TOKEN_2` set (so
`errors.test.ts` and the cross-user cases run) and, against a backend
with a stub harness, `CONTRACT_RUNS_STUB=1`.

### The runs cases

The runs operations are under the generic cases (`auth.test.ts`: 401
without / with a bad credential — `startRun`'s fixture is a
**background** run so an anonymous call is a 401 too; `errors.test.ts`:
`{}` → `invalid_request`). `runs.test.ts` adds:

- **validation** (no run started): non-UUID `runId` / `threadId` → 422;
  `resume[]` without `forwardedProps.previousRunId` → 400; an unknown
  `forwardedProps.model` → 400 `unknown_model` with no run left behind
  (`getRun` 404); a user message part the backend cannot give the model
  (an `audio` part, an unsupported image type, malformed base64) → 400
  `invalid_attachment`, likewise with no run, and so is an anonymous
  `file` attachment (a cloud file by id) or an `inlineFile` whose
  `dataUrl` is not an image / PDF / text file (0.4.1); a malformed 0.4.0 run
  option (`research`, `allowedMcpServerIds`, an `attachments[]` entry of
  each kind, `referenceImage`, `localMcpServers[]`) → 422
  `invalid_request`; anonymous background start → 401 `auth_required`;
  an `ephemeral` resume (0.8.0) → 400 `invalid_request`, and with a token
  an `ephemeral` background start too; `ephemeral: "maybe"` → 422. The
  agent (0.9.0, H2/H3): an unknown `forwardedProps.agent` → 400
  `unknown_agent` with no run; `deep` on a model whose `agents` lacks it
  → 400 `agent_unavailable` (skipped where every model lists it); with a
  token, `deep` on a background start → 400 `agent_interactive_only`.
- **agents** (stub, 0.9.0): `agent: "native"` runs like no agent, so
  does `agent: "standard"` (its alias since 0.11.0, H38), and so does
  every agent the first served model lists.
- **credentials**: `getRun` / `streamRunEvents` / `cancelRun` with no
  credential or a malformed `X-Run-Token` → 401; `listRuns` with only a
  run token → 401; an unknown run → one identical 404 body from all three
  operations, with a random run token and with a bearer token.
- **start, interactive** (stub): 200 `text/event-stream`, `X-Run-Token`
  valid against `RunToken` (anonymous only), `Location`; every `data:` is
  a valid AG-UI `Event`; `RUN_STARTED` first (matching ids, no SSE id);
  `RUN_FINISHED` / `RUN_ERROR` last (no id); every other event bar a
  `gap` carries a strictly increasing `RunCursor` id. A failed run ends
  with `RUN_ERROR` whose code matches `Run.error`. An interactive run's
  `goal` / `maxSteps` / `step` are null. Every 0.4.0 run option is
  accepted, with local MCP credentials in `state`, and the credential
  appears in neither the stream nor the run resource.
- **ephemeral runs** (stub, 0.8.0, Q135/Q136): steered to `interrupt`,
  an `ephemeral` run still finishes succeeded (it has no tools to pause
  on); with a token, no `X-Run-Token`, the bearer reads, replays and
  cancels it, `listRuns` on its thread is empty, and a second user gets
  404.
- **idempotency** (stub): the same body again (anonymous: with its run
  token) replays the identical stream; a taken `runId` — anonymous
  without its token, on another thread, from a signed-in user, the
  caller's own on another thread or in another mode, a second user —
  answers 409 `run_id_conflict` with one identical body.
- **run-token scoping** (stub): with its token → 200; another token →
  404; none → 401; a signed-in user → 404.
- **rejoin** (stub): no cursor, `after=0` and the full stream agree;
  `after=<id>` and `Last-Event-ID: <id>` give exactly the tail after it
  (first, middle, last id); `after` wins over `Last-Event-ID`; a
  malformed or beyond-the-log cursor → 400 `invalid_request`.
- **cancel** (stub): cancelling mid-stream (twice) closes the live stream
  with `RUN_FINISHED { outcome: { type: "cancelled" } }`, both answers
  `cancelled`, a rejoin closes the same way; a finished run is returned
  unchanged, every time; an interrupted run → `cancelled` with no open
  interrupts.
- **interrupt + resume** (stub, Q24): `RUN_FINISHED` interrupt outcome
  equal to `Run.openInterrupts`; a `resume[]` that misses, over-covers or
  is on another thread → 409 `invalid_state`; an exact one starts a run
  that succeeds with `previousRunId` set, and the interrupted run stays
  `interrupted`. One live resume at a time (a second → 409
  `run_already_resumed`); a resume that failed before applying the
  answers frees them, one that failed after → 409 `run_answer_applied`
  with the run still `interrupted` (Q63, Q64; the stub's
  `failBeforeApplying` knob picks which).
- **list** (stub + token): newest first, `pageSize=1` walk with
  `nextPageToken` (no duplicates or gaps), `status` (repeated), `mode`,
  `parentRunId` filters, `pageSize` 0 / 101 → 422, garbage or
  filter-mismatched `pageToken` → 400, another user lists nothing.
- **background** (token): a thread the caller does not own → 404 (or 503
  `unavailable` on a backend without a store for background runs); with
  `CONTRACT_THREAD_ID`: 202 `RunAccepted` + `Location`, the retry → 202,
  `getRun` `queued` / `running` with its `goal` and `maxSteps`, another
  thread → 409, then cancelled.
- **tasks** (stub + token, 0.5.0): an interrupted chat run answered by a
  resume names it as `currentRunId` and both carry the root's
  `rootRunId`; `listRuns` `current` / `rootRunId` / `topLevel` /
  `delivered` (`true`, `false`, absent) select accordingly; `answerRun` on
  a top-level run → 409 `invalid_state` (the run stays `interrupted`),
  unknown or another user's → the same 404 as `getRun`, a run token → 401;
  `markRunDelivered` on an interactive run → 409 `invalid_state`, unknown
  or foreign → 404, a run token → 401. With `CONTRACT_THREAD_ID`: a
  background task is its own root and current run, `markRunDelivered` is
  409 until it ended and then 200 `delivered: true`, twice. **Not
  reachable from here:** the stub spawns no sub-agent run and nothing
  executes a background run, so `answerRun`'s 202 / `answerPending` /
  `run_already_answered` / `limit_reached`, `childrenAsking`, and
  delivering a succeeded task are covered by agent-py's
  `tests/test_runs_tasks_pg.py` on a real database.
- **compacted replay** (`CONTRACT_COMPACTED_RUN_ID`): `RUN_STARTED`,
  `CUSTOM hummingbird.gap` (valid `RunGapEventValue`),
  `MESSAGES_SNAPSHOT`, …, the closing event.
- Every `Run` body the cases see is checked against `Run` and the
  `status` ↔ `result` / `error` / `openInterrupts` / `finishedAt` rule.

**The stub harness.** A backend under test exposes a model-free harness
for these cases (agent-py: `RUNS_STUB_HARNESS=true`,
`runs/stub_harness.py`) steered per run by `forwardedProps.conformance`
— an open `RunForwardedProps` key every real harness ignores:
`{ outcome?: "succeed" | "fail" | "interrupt", steps?: 1..20,
stepDelayMs?: 0..10000 }`. Each step streams some text; `interrupt`
ends with one `approval` interrupt, and a run answering it succeeds;
`stepDelayMs` keeps a run live long enough to cancel it.

The suite is not in CI yet (CI starts no backend); that comes with the
reverse-proxy / compose setup.
