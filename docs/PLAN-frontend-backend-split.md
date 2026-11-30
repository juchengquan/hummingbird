# Plan: Frontend / backend split

Status: **Phases 0–5 shipped (waves 1–17, #294–#317): one backend (agent-py) behind the contract, the Next app a frontend in `apps/web` with its own env and image, the run tables reshaped. Wave 18 is follow-ups (Q175–Q177); then `e2e-live` becomes required (Q170) and this plan is done. Phase 6 is a list of possible next steps, each its own plan when picked up (Q173).** Decided in a design interview
on 2026-11-21. Supersedes the open parts of
[`PLAN-backend-extraction.md`](PLAN-backend-extraction.md), whose Phase 1
(single `apiClient` + Zod schemas + `docs/API.md`) shipped and is the
starting point here.

## Why

Today the same backend logic lives in three places — the Next.js routes
(`app/api/**` + `lib/server/**`), `services/agent-py` and
`services/agent-ts` — and every fix has to be made, reviewed and tested
three times. The goals:

1. **One backend owns the logic.** The frontend becomes a client of it.
2. **Frontend and backend deploy separately**, each on its own schedule.
3. **A standard, harness-agnostic contract** between them, so the agent
   loop can move onto an agent harness (LangChain `deepagents`, the
   Claude Agent SDK) without the frontend noticing.
4. Separate codebases later, once the contract package is the only thing
   the two sides share.

## Where we start (coupling survey, 2026-11-21)

- **API layer: already decoupled.** Every frontend→backend call goes
  through `lib/client/api-client.ts`; wire shapes are Zod schemas in
  `lib/shared/api-schemas.ts` + the SSE protocol in `docs/API.md`. Six
  surfaces (chat, summarize, extract, URL fetch, MCP proxy, image-URL
  refresh) exist in all three backends, chosen per account.
- **Data layer: tightly coupled.** The browser is the system of record
  (Zustand + localStorage + IndexedDB). Cloud sync (`lib/client/sync/`,
  ~3k lines) writes ~18 tables straight through `supabase-js` under RLS;
  the memory panel and account instructions do too; files upload to
  Supabase Storage from the browser; task events arrive over Realtime.
- **18 of 25 API routes exist only in Next.js:** all task routes
  (create / cancel / children / respond / stream / sweep / schedules /
  jobs tick), embed, memory extract, editor AI (`ai/command`,
  `ai/complete`), extract-table, share, files refresh-url, csp-report.
- **Next.js also does server work:** OAuth callback (session cookie),
  share pages rendered with the service-role key, the per-request CSP
  nonce (`proxy.ts`), the sandbox frame headers, and a Vercel Cron that
  enqueues scheduled tasks every minute.
- **agent-ts is not independent:** 11 files import the Next app's
  `lib/server` / `lib/shared`, and its Docker build copies `lib/` in.
- **agent-py already executes every background task** (start, respond,
  child fan-out/fan-in, cancel checks, lease reaping) but owns no task
  HTTP route, and has no data-access code for conversations, messages,
  workspaces, files, profiles, memories, shares or schedules.

## Decisions

| # | Decision |
|---|---|
| **Goals and constraints** | |
| Q1 | One backend owns the logic; frontend and backend deploy separately; standardized contract; separate repos possibly later |
| Q2 | Local-first and anonymous mode stay supported |
| Q3 | Supabase stays the platform (auth, Postgres, Storage). **Revisit later** — avoid deepening lock-in where that is cheap |
| Q4 | Incremental: the app works after every PR; no big-bang rewrite |
| **Shape of the split** | |
| Q5 | Browser sync keeps writing to Supabase directly (it is replication, not business logic), behind a narrow sync-target interface so it could later point at a backend API |
| Q6 | `services/agent-py` is *the* backend |
| Q11 | A TypeScript backend stays possible as a **second implementation of the published contract**, gated by a shared, language-neutral conformance suite. Today's agent-ts is frozen (no new endpoints) and stops importing the Next app's `lib/` |
| Q9 | The frontend server holds no secrets and touches no database: share pages fetch from the backend, the scheduler moves into agent-py, all API routes leave Next.js |
| Q12 | Next.js stays as the frontend framework, frontend-only (static export / SPA not in scope) |
| Q25 | The sign-in session lives only in the browser (supabase-js, client-side callback); no server cookies |
| Q10 | One repo: `packages/contract` + the frontend + `services/agent-py`. Separate builds, deploys and versions. Moving the Next app into `apps/web` is a mechanical step deferred to Phase 5 (it would conflict with every PR before then) |
| Q21 | Backend served on the **same origin** through a reverse proxy (`/v1/*` → agent-py, everything else → Next). Bearer JWT on every request, so splitting origins later is free. **Revisit later** |
| **The contract** | |
| Q8 | The frontend never knows which harness runs. Harness adapters translate into the internal event model |
| Q13 | **AG-UI 1.0** is the wire encoding for agent runs. The backend's own internal event model stays the source of truth; AG-UI is an encoder that can be swapped |
| Q14 | A2A only later, as an optional edge of the backend (see [`PLAN-a2a-interop.md`](PLAN-a2a-interop.md)), never the frontend↔backend wire |
| Q19 | **Spec-first.** Hand-written OpenAPI 3.1 + the pinned AG-UI JSON Schema live in `packages/contract`; Pydantic models and TypeScript types are generated from it; the conformance suite reads the same spec. The Zod schemas are generated from it or retired |
| Q22 | Paths carry a major version (`/v1`); within a version changes are additive and clients ignore unknown event types; a breaking change ships as `/v2` alongside `/v1`. This is transitional: once the migration is done, old surfaces are removed outright |
| Q23 | Editor AI (`ai/command`, `ai/complete`) stays a plain streaming endpoint in the AI SDK stream format Plate consumes — the one exception to Q13 |
| **Runs** | |
| Q7 | Run lifecycle as specified below: AG-UI events + a run resource modelled on the LangChain Agent Protocol, with our extensions |
| Q15 | The browser owns the conversation history and sends it with each run (AG-UI `RunAgentInput.messages`); the backend checkpoint covers one run only |
| Q16 | Anonymous runs keep their event log in backend memory for a short time (~15 min); background runs require sign-in |
| Q17 | Every event is kept while a run is live; on finish the log is compacted to messages, tool calls/results, interrupts and the result (deltas dropped after ~24 h); background runs keep their compacted log as long as the task exists. **Until Phase 5 background runs are not compacted**: the old task routes and the tasks panel fold the full log |
| Q18 | Frontend uses `@ag-ui/client` wrapped in our own hook feeding the Zustand message store — not CopilotKit, not `useChat` + a converter |
| Q20 | Anonymous runs are addressed with a per-run secret token (`runToken`); the backend enforces anonymous per-IP rate/budget limits (today's `REQUIRE_AUTH_FOR_AI` moves there) |
| Q24 | Answering an interrupt starts a **new run on the same thread** with `resume[]` (AG-UI semantics). A background "task" is a thread of runs |
| Q27 | Runs reuse the existing `tasks` / `task_events` / `task_jobs` tables during the migration: a run is a `tasks` row (with `mode`), the thread is the conversation. The old task routes and the runs API read the same rows, so nothing is copied or written twice. Old surfaces only see `mode = 'background'`. **Phase 5 renames and reshapes** them into the long-run model (below) |
| Q28 | Interactive runs execute in the API process that received `POST /v1/runs`, streaming to the caller while writing every event to the log; background runs go through `task_jobs` + the poller. If the process dies mid-turn the run is failed (reaper), not handed to another worker |
| Q29 | Rejoin reads the event log: readers in the run's own process get events in memory; readers elsewhere poll the log (~250 ms). Postgres LISTEN/NOTIFY only if polling becomes a problem |
| Q30 | The run event log is a **replay buffer, not the transcript**: text deltas are stored coalesced (flushed every ~100–250 ms), compacted on finish (Q17), and deleted after a retention window while the run row stays. `messages` remains the durable record of a conversation. Partition `run_events` by time only once volume calls for it |
| Q31 | **Harness state stays outside the contract.** A harness's own persistence (LangGraph checkpointers, Claude Agent SDK sessions) is stored opaquely, keyed by run/thread — in `checkpoint` jsonb or harness-owned tables in their own schema — and never shapes `runs` or the API, so swapping harnesses touches neither the contract nor the frontend |
| **Frontend switch (Phase 3)** | |
| Q32 | Chat moves to `/v1/runs` at parity with today's agent-py `/v1/chat` (which already drops attachments, local MCP, code interpreter, citation checks, reasoning effort, memory opt-out, reference images). Catching up with the Next chat route is a **separate backend track** running alongside, and must finish before Phase 5 |
| Q33 | A fourth backend option, **"agent-py (runs)"**, beside `ts` / `python` / `ts-service` (store migration v35, off by default). Once stable, "agent-py" means runs and the old `/v1/chat` path goes in Phase 5. The switch stays per browser (localStorage) for now |
| Q34 | Signed-out users may pick the runs option too (anonymous runs with `runToken`); otherwise they stay on the Next route until Phase 5 |
| Q35 | On runs, `renderUI` and `askUser` **pause the turn** (interrupt) and the answer resumes it (Q24), using the task strip's answer cards. Typing a new message instead cancels the paused run and starts a new one; mini-forms that pre-filled the composer become answer cards |
| Q36 | **Stop cancels the run on the server**; after a reload the browser rejoins an in-progress run (active run id saved per conversation, as tasks do). A reload replays the run from the start and folds it onto the saved message, because AG-UI's verifier rejects a stream that starts mid-message; reconnects within a live session resume from the cursor. A closed tab no longer stops the answer. An anonymous run's interrupt expires with its ~15-min memory log (resume then fails `invalid_state`) |
| Q37 | `@ag-ui/client`'s event checks and state handling with **our own transport** (cursor rejoin, `Last-Event-ID`, `X-Run-Token` — `HttpAgent` can't do these). The AG-UI → store step is a pure function tested against agent-py's recorded run streams |
| Q38 | The tasks panel moves in a later wave, after chat: it needs background answers as new runs, children via `parentRunId`, and cancel through runs first |
| Q39 | A small Playwright smoke test (browser → agent-py with the stub harness: send, stop, reload + rejoin, answer an interrupt) ships with the chat switch |
| Q40 | While an agent service serves chat (`python` / `ts-service` signed in, `python-runs` always), the model picker offers only the models it accepts (the `anthropic/*` allowlist, no Auto), and a selected model it can't run is switched to its default with a visible note — not a 400 on every message, and never silently |
| Q41 | A background run's answers start the new run from the paused run's checkpoint plus the `resume[]` answers (the Q24 way); the paused run stays `interrupted`. Each paused task is answered one way only: after a runs resume, `/api/tasks/:id/respond` refuses it (409), and a task answered the old way can't be resumed through `/v1/runs` (409). The old route works unchanged until Phase 5 **Amended by Q57–Q60:** as shipped, a failed resume could repeat an approved tool and the per-task marker blocked a task's second question |
| Q42 | Local MCP credentials go to **interactive** runs only, in a request field agent-py never stores or logs (not `forwardedProps`), re-sent on each resume. Background runs refuse local MCP, as the Next task routes do. agent-py gets `MCP_ALLOW_PRIVATE_HOSTS` with Next's semantics |
| Q43 | The code interpreter stays Next-only until a short trial shows how microsandbox runs beside agent-py (a separate service agent-py calls over HTTP, or another way); the trial writes findings, not code |
| Q44 | `/v1/runs` keeps its 16 MB body cap. Large inputs go by reference: cloud files by id (agent-py checks the owner itself — its Storage client bypasses RLS), bookmarks as capped text, inline bytes only for a signed-out user's small files |
| Q45 | Local MCP credentials ride in AG-UI `state` (`hummingbird.localMcp`), never a header (Caddy access logs record custom headers); the server list without credentials goes in `forwardedProps`. agent-py holds them in a `repr=False` field and a test checks they never reach `tasks` rows or logs |
| Q46 | Research mode is a `research: true` run option (`mode` already means interactive / background) and agent-py gets the research task prompt Next's `buildTaskSystemPrompt` had — fixing research tasks on the old route too, which share the executor **As shipped** this only helps with an Anthropic model picked: the default model fails in the worker (Q55), and background prompts carry no file id for `searchFiles` |
| Q47 | The rendered file header carries the file id for cloud files, on Next and runs, so `searchFiles` can be called (RAG mode can't work without it today) |
| Q48 | The per-task allowed MCP servers list is enforced everywhere it applies: agent-py background and interactive runs, and Next's chat route (nothing reads it today) |
| Q49 | Background runs on `/v1/runs` refuse `attachments` (400 `invalid_request`) like local MCP — the Next task routes take none and the wave-6 tasks panel sends none; lifted when a need appears, never silently ignored **Correction:** the task routes do take images, as message parts; only `attachments` are refused |
| Q50 | The persona MCP picker lists local-mode servers too, marked as not available in tasks: the allow-list filters both modes (Q48) and an empty list stays "no MCP", so personas made before this tick their local servers once |
| Q51 | A resume keeps the paused run's MCP allow-list on both sides: the browser saves it (ids only) with the run pointer, so blocked servers and their credentials aren't sent from a reload or another tab; agent-py saves it with the paused run and lets a resume narrow it, never widen it (no saved state → no MCP) **As shipped** this held for interactive runs only: a background resume ignored a narrower list (fixed in 5c) |
| Q52 | A user message records its persona's id and MCP allow-list (`messages.turn_persona`, 0044), and the send pipeline takes the persona from the history, never from the caller: every resend uses the persona's current prompt, model and skills with the saved list as a ceiling, which holds if the persona is deleted or absent on this device |
| Q53 | The background executor is fixed before the tasks panel moves, as wave 5c; every bug gets a test that fails first on a real database or a scripted model server |
| Q54 | CI runs agent-py's Postgres tests against a real database (`bun run test:db`, job `agent-py-db`), to be required for merge |
| Q55 | Tasks take only models they can run: the UI offers those (no Auto) and switches with a note (as Q40), the server answers 400 before creating the task, and no key / no model fails the task. The stub step fn needs an explicit test setting; success is never faked |
| Q56 | Schedules don't suddenly go live: in 5c one without a model fails with "no model"; in wave 6, once results are visible, new schedules get a default model and existing ones are paused until their owner re-enables them |
| Q57 | A background run's question can be answered again only if the failed / cancelled resume never applied the answer; otherwise the task shows failed ("run again" is a new task) and the approved tool is never replayed |
| Q58 | "Answered the old way" is per question (the question's id), not per task |
| Q59 | A sub-agent's question is answered in place and shown on the parent task: a named exception to Q24, children only. 5c fixes the card and the old route; wave 6 adds the runs endpoint |
| Q60 | Cancel means the whole task, on old and new paths: its chain of answers and its children, and the question doesn't reopen. Cancelling one child skips it and the parent continues |
| Q61 | Tasks use runs only while "agent-py (runs)" is selected, and each task stays on the path it started on. Before that is a default, check token signing: agent-py accepts HS256 only *(done, Q106: ES256 / RS256 from the JWKS too)* |
| Q62 | Migrating 0045 never starts a model call: a parent left waiting on ended sub-agents fails ("run it again") |
| Q63 | Q57 extends to chat on runs (an applied interactive answer can't be given again), as a small PR after 5c *(done: migration 0046; agent-py stamps a chat resume before its answers take effect, in Postgres and the memory store; a later answer is `409 run_answer_applied` and the client drops the card and asks to resend)* |
| Q64 | After an applied answer fails, the paused run stays as it is (a second answer is a 409); wave 6 shows the chain's last run |
| Q65 | A short smoke test against the real Anthropic API before 5c merges; the fakes accepted requests the API refuses. **Ran 2026-11-26 (wave 10): passed**, after fixing the empty `ANTHROPIC_BASE_URL` that sent every call to `""` (`anthropic_client.py`) |
| Q66 | Watching a task reads its status alone, not the whole row (checkpoint included), and polls every 5 s while it is paused on a question |
| Q67 | A task whose model it can't run falls back to Haiku (agent-py's own default), not Sonnet |
| Q68 | Scoping the saved task pointer to the signed-in account waits for wave 6 |
| Q69 | The tasks panel lists all the user's tasks across conversations, the ones that need an answer first, several running at once (capped by Q72). The API grows a task identity: the root run, its current (latest) run, research or not |
| Q70 | Whichever browser opens next writes a finished task's result into its conversation, with an id derived from the task so a second write is a no-op, and the server marks the task delivered. The result is the whole answer across the task's runs, not the last run's text |
| Q71 | A task takes images in its message (Q49 corrected), doesn't tell the model to search files it has no id for (until Q49 is lifted for cloud files), honours "store files locally", and never offers Auto |
| Q72 | At most 5 active (queued, running, or paused on a question; amended at the seam, since resumes are exempt) top-level tasks per user, refused before anything is created; sub-agents count against their parent: 5 per spawn, 20 per task |
| Q73 | Schedules: a new schedule gets Haiku (Q67), shown in the editor; existing enabled ones are paused until their owner re-enables them; results appear in the list and go into the schedule's conversation (Q69, Q70); all the workspace's cloud MCP servers, servers needing approval pause the task. Per-schedule server choice later |
| Q74 | A browser notification when a task needs an answer, fails or finishes: once each, hidden tabs only |
| Q75 | Each run stores its root task (`root_run_id`); a task's current run is computed in SQL: the newest successor that holds the question (live, done, or ended after applying). A resume that failed before applying is a dead branch: the question shows again, with the failure as a note |
| Q76 | The runs panel lists and drives every task, old-path and scheduled ones included; "stays on its path" (Q61) governs only the browser that launched it |
| Q77 | Delivery is marked in `tasks.result_delivered_at` (no FK), set through `POST /v1/runs/{root}/delivered` after the browser wrote the message and sync drained. Failed / cancelled tasks write no message. The message, research document and artifact get ids derived from the task |
| Q78 | The whole-answer text and its citation check are built on the server when a task settles, across the task's runs |
| Q79 | The 5-task cap counts a parent waiting on sub-agents, never an answer (resumes are exempt); the old `create_task_run` is capped too under the same lock; a schedule fire at the cap creates the task already failed `limit_reached`; the error is 409 `limit_reached` |
| Q80 | Re-enabling a schedule with no model sets Haiku and shows it; one conversation per fire; the contract's "null falls back to the default" text is corrected |
| Q81 | A task that hits its step limit delivers what it has with a visible "stopped at the step limit" note; a spawn on the last step still uses its children's results |
| Q82 | A real-stack browser job in CI (GoTrue, PostgREST, Next, the worker, a scripted model): on PRs touching tasks / runs and nightly; required after two green weeks |
| Q83 | A message's "this was a task turn" marker (`Message.taskTurn`) stays local: on another device Edit / Regenerate / Retry of it is a chat turn. A synced column can come later |
| Q84 | Tasks need sign-in on both paths: the Task toggle, the board's "Run as task" and `/research` are hidden or refused while signed out, on the old path too |
| Q85 | A task's title in the list is its goal (one line), with the conversation's name under it, on the runs list and the old panel alike |
| Q86 | The model is never given a generated image's temporary URL (Minimax's, which expires in hours): an image saved to Storage keeps its stored link, so a remix can pass it back; one that isn't saved reads "Shown to the user above your reply" (chat and tasks). A failed background upload keeps the image inline, not as the temporary URL. Messages already written stay |
| Q87 | A run's result lists its generated images (`RunResult.images`, contract 0.5.1); a parent's result gathers its sub-agents' too. Delivery takes images from the result, the stream only for results written before |
| Q88 | The two 54000 refusals are told apart by a hint (0050): `task_cap` (5 active tasks) and `job_queue` (20 queued jobs); Next and agent-py map them to the same wording |
| Q89 | Every collapsed panel or sidebar (zero width, still mounted) is `inert`: out of the tab order and the accessibility tree |
| Q90 | Wave-6 leftovers: the worker's claim and `task_waits_on` read 0048's `awaiting_children` column; the timing test waits on events; a real-stack image test (fake image endpoint) |
| Q91 | Wave 7 is built on one branch by the integrator, test-first, no parallel agents |
| **Wave 8 (2026-11-25)** | |
| Q92 | The code interpreter moves onto runs in agent-py as the Q43 trial lays out (embedded SDK, `code_sandbox/`, `runCode`, `sandboxFiles` by id, charts / files / `code_result` out), registered only where a startup check passes (KVM, macOS arm64, or a remote microsandbox key). The production host is decided separately |
| Q93 | `runCode` runs in interactive and background runs alike; a background run mounts cloud files only, by id (no inline data, as Q49); a signed-out interactive run may send inline files within the 16 MB body |
| Q94 | A run's result lists its code output (`RunResult.codeResults`, `RunResult.files`, contract 0.5.2, additive); delivery writes them into the message as `codeResults` / `generatedFiles`, each file also a `file` artifact, as a chat turn stores them. **Corrected while building:** a chat turn keeps a chart in `generatedImages` (mode `t2i`), so delivery does too — the chart is in `RunResult.images` (mode `code`) |
| Q95 | agent-py pins `microsandbox==0.8.2` exactly (chosen over the two-week age rule; 0.8 replaces 0.7's APIs) with its own `MSB_HOME`; Next stays on the Node SDK 0.5.7, its upgrade a separate item **Dropped (Q107):** Phase 5 removes Next's code interpreter, so it stays on 0.5.7 |
| Q96 | The wave ends with the Q65 real-model smoke (`.env` key, a few Haiku calls) and the trial's manual sandbox check on the dev Mac (agent-py on the host): print, chart, mounted CSV, `/tmp/outputs` file, timeout, cancel mid-run |
| Q97 | `e2e-live` becomes a required check after two green weeks (from 8 Dec), confirmed with the owner before the branch protection changes; outside the wave's PR |
| Q98 | agent-ts keeps giving its model the temporary image link (frozen, removed in Phase 5); recorded in its README's known issues |
| Q99 | Wave 8 is built like wave 7: one branch, the integrator, test-first, no parallel agents |
| **Wave 9 (2026-11-25)** | |
| Q100 | Wave 9 is Phase 4 (editor AI on agent-py), the token-signing check (Q61) and the plan's housekeeping. "agent-py (runs)" as the default, with the backend switch a synced account setting, is wave 10; Phase 5 follows in waves of its own |
| Q101 | Plate stays in the browser: it renders the document into the prompt's inputs with the helpers the route uses today (`getMarkdown`, the selection markdown with block ids, the table cells); agent-py owns the prompts (ported from `app/api/ai/command/prompt/` + `utils.ts`) and never sees a Plate value. A shared fixture pins the ported prompts to Next's, as Q47's did |
| Q102 | On agent-py the editor takes the `anthropic/*` allowlist as chat does (Q40): the picker offers those, a model it can't run is switched with a note, and Next's Gemini Flash / GPT-5.5 defaults (the tool choice included) become `AGENT_DEFAULT_MODEL` |
| Q103 | A browser with its own gateway key keeps the editor on the Next route; agent-py never takes a user's key. What happens to the setting is Phase 5's |
| Q104 | `POST /v1/ai/command` speaks the AI SDK UI message stream (SSE, `x-vercel-ai-ui-message-stream: v1`) with the route's parts (text deltas, `data-toolName`, `data-comment`, `data-table`); `POST /v1/ai/complete` a plain text stream. Both in `openapi.yaml` (contract 0.6.0, additive); the Next route's recorded streams are the fixtures agent-py's are checked against. Plate's client is unchanged (Q23) |
| Q105 | The editor goes to agent-py on `python` / `python-runs`, like summarize; `ts-service` stays on Next (agent-ts is frozen). agent-py keeps Next's gates: `REQUIRE_AUTH_FOR_AI`, the 32 MB body cap, plus the per-IP limit its other model endpoints put on anonymous callers |
| Q106 | agent-py verifies Supabase's asymmetric signing keys (ES256 / RS256 from the project's JWKS, cached) beside HS256, so a project on the new keys isn't refused; tested with a locally signed token and a fake JWKS, plus the wrong-key, wrong-algorithm and `alg: none` refusals. Closes Q61's check |
| Q107 | Housekeeping: the status line; each wave-6 survey item checked against the code and marked (one not fixed becomes a wave-9 item, told to the owner first); Q95's Next SDK upgrade dropped (Phase 5 removes that code) |
| Q108 | Built like waves 7 and 8 (one branch, the integrator, test-first, no parallel agents); ends with a real-stack browser test of the editor's generate / edit / comment / complete on agent-py with a scripted model |
| **Wave 10 (2026-11-26)** | |
| Q109 | agent-py runs 2 of the catalog's 13 models (the `anthropic/*` ones); Next's default (`deepseek/deepseek-v4-flash`) and 10 others go through the Gateway, Minimax, Ollama or OpenRouter. So wave 10 is provider parity in agent-py, and the default flips in wave 11, with no model lost |
| Q110 | (wave 11) The stored backend choice becomes optional: unset means "follow the deploy" (runs when agent-py is configured, else `ts`). Store v36 turns every stored `"ts"` into unset (it was the old default; a deliberate pick can't be told apart); `python` / `ts-service` stay. A browser moved this way gets one toast saying so and where to switch back **Built (wave 11):** stored as `null`, recomputed on every load from `NEXT_PUBLIC_AGENT_PY_URL` (`@/shared/chat-backend`); the choice is decided in zustand's `merge`, where a fresh browser — nothing stored — keeps the default as a default. The moved notice is an in-memory flag the migration sets |
| Q111 | (wave 11) The choice syncs as `profiles.chat_backend` (migration 0051, nullable, the four known values), read on sign-in like `memory_enabled`: a server value wins, else an explicit local choice is pushed up; every change writes through. Signed-out browsers keep it locally. agent-py doesn't enforce it **Built:** `lib/client/supabase/chat-backend.ts` + `reconcileChatBackend`, run with `memory_enabled`'s sign-in read; the account menu writes each choice through |
| Q112 | The PR that flips the default merges only after the Q65 real-model smoke passes, plus one call per provider with a key **Met:** the Q65 smoke with Minimax passed 9/9 on wave 10's head; rerun on wave 11's |
| Q113 | Built like waves 7–9; wave 11 ends with a real-stack browser test (fresh browser on runs, a moved browser's toast, the choice following a sign-in into a second browser) **Built:** `e2e-live/backend-default.spec.ts` — a fresh browser on runs (no choice stored), a v35 browser moved and told once then switched back by hand, a choice saved on the profile and taken by a second browser on sign-in |
| Q114 | Every provider Next uses also accepts the Anthropic Messages format (the Gateway's `/v1/messages`, OpenRouter's `/api/v1/messages`, Ollama ≥ 0.14, Minimax already `"type": "anthropic"`). agent-py keeps its one Anthropic-SDK harness and picks the client (base URL + key) per model from `config/models.json` routes and `config/providers.json`, as Next does. A probe makes one real call per model (stream, tools, thinking, an image) before building; if the Gateway refuses non-Anthropic models on `/v1/messages`, the Gateway alone gets an OpenAI-compatible adapter **Built (option 2, owner's call):** the probe reached Anthropic and Minimax (M2.7, M3, M3.1 Flash: stream, tools, thinking, an image, a tool round trip); no Gateway or OpenRouter key was available, so those routes are built on the Messages format and covered by recorded fixtures only — unverified live. A provider URL that is plain http, loopback or private is skipped with a warning, as Next's `isSafeBaseUrl` does |
| Q115 | `anthropic/*` models keep going to Anthropic directly when `ANTHROPIC_API_KEY` is set; otherwise they take their catalog route (the Gateway) |
| Q116 | What a model can do follows the catalog's flags, as on Next: no `supportsVision` → images refused; thinking only where `supportsReasoningEffort`; prompt caching only on `anthropic/*`; the editor's tool choice and the suggestion chips stay on `AGENT_DEFAULT_MODEL`; a model the probe finds can't call tools is chat-only (no tools on runs, not offered for tasks) **Corrected while building:** Next doesn't refuse images for a model without `supportsVision`, so neither does agent-py. Minimax answers a forced `tool_choice` in plain text, so every forced tool call (the editor's tool choice and elements, memory extraction) runs on the model only when it is `supportsStructuredOutput`, else on the default. Minimax models think before answering unasked and use up a 60-token ghost-text budget (0 of 8 live completions had text): a new catalog flag `thinksUnprompted` gives them room, the text cut at the old length (6 of 6). `supportsTools` / `thinksUnprompted` are optional in the Next schema, which ignores both |
| Q117 | Tasks run on every model the probe finds tool-capable, not only `anthropic/*` |
| Q118 | OpenRouter `fallbacks` go as OpenRouter's `models` list (checked by the probe; dropped with a README note if ignored); `openrouter/auto` as is; the app's `auto` uses the catalog's `routing` pair whatever its provider |
| Q119 | `GET /v1/models` (contract 0.7.0, additive) lists the ids agent-py has a provider key for, with the catalog's flags and whether tasks can run on it; the chat picker, the model-switch rule and the editor's list read it instead of the built-in Anthropic-only list. agent-ts stays Anthropic-only (frozen) **Built:** each entry is `{id, tasks}` (the browser has the catalog's flags already). The switch guard waits for the first answer, so a stored pick the built-in list lacks isn't switched away on reload; until then, or when it can't be read, the built-in `anthropic/*` list stands |
| Q120 | The probe and the smoke use real keys the owner puts in `.env` (`AI_GATEWAY_API_KEY`, and `OPENROUTER_API_KEY` / `MINIMAX_CN_*` / an Ollama if used); only those lines are read, never printed. A provider without a key is covered by recorded fixtures only, and the PR says so **Done:** the keys came from the owner's workspace file: Anthropic and Minimax (priority, with M3.1 Flash added to the catalog alongside M3). The Q65 smoke passed (after fixing the empty `ANTHROPIC_BASE_URL` that sent every agent-py call to `""`), and with Minimax 9/9 |
| **Phase 5 (2026-11-27)** | |
| Q121 | agent-py becomes required and the chat-backend switch goes: `ts`, `python` and `ts-service` are removed, runs is the only path. A later TypeScript backend would be a deploy URL, not a user setting. The dev docs say to run agent-py too |
| Q122 | Phase 5 is four waves: **12** closes the gaps (nothing removed; every Next-only surface onto agent-py; ends with a real-stack guard against any `/api/*` request); **13** removes (Next API routes + `lib/server` behind them, the server cookie client, the switch, agent-ts, agent-py's `/v1/chat` router, the cron, the frontend's server secrets); **14** moves the Next app into `apps/web`; **15** the table reshape (Q27), grilled when reached |
| Q123 | Signed-out non-chat calls (URL fetch, summarize, extract, extract-table, the local-mode MCP proxy, embed) are served by agent-py anonymously, under per-IP limits and `REQUIRE_AUTH_FOR_AI`, as anonymous runs are. Account-bound ones (share, schedules, memory extract, stored-file links, cloud MCP) stay signed-in only |
| Q124 | The editor's own-gateway-key setting is removed (agent-py never takes a user's key, Q103): a store migration drops it and shows one note |
| Q125 | The Explain-selection popover moves onto runs: an interactive run on a temporary thread, not saved to the conversation, no tools (Q135) |
| Q126 | Tasks started the old way (their pointers, children and answers) are followed through `/v1/runs` — the same `tasks` rows, nothing migrated |
| Q127 | Share pages always read from agent-py; the server-rendered admin-key fallback goes |
| Q128 | Next stays a server (the per-request CSP nonce makes every page dynamic), with no secrets. A static export with a hash-based CSP is a revisit |
| Q129 | agent-ts is deleted in wave 13 (the service, its CI job, the `ts-service` option); a future TypeScript backend starts fresh against the conformance suite |
| Q130 | Wave 12 turns agent-py's scheduler loop on where its worker runs (checked on the real stack); wave 13 deletes the Vercel Cron and `vercel.json`. Both claim fires the same guarded way, so they overlap safely |
| Q131 | No mock answer: with no model provider configured, the picker and the chat say so plainly, with a pointer to the setup docs. The e2e suites keep the scripted model server |
| Q132 | `app/auth/callback` (no caller: sign-in is password-only) and `/api/tasks/sweep` (agent-py's reconciler does it) are deleted in wave 13, the callback off the local GoTrue allow-list too |
| Q133 | Beyond the usual gates: from wave 12 the real-stack suite fails on any browser request to `/api/*` on the default backend; wave 13 adds a build check that the frontend env and bundle name no AI key, service-role key, `MCP_ENCRYPTION_KEY` or `CODE_SANDBOX_*` |
| Q134 | Signed-out calls on agent-py: an optional-user dependency (a bearer if sent, else anonymous keyed by IP, refused `401 auth_required` under `REQUIRE_AUTH_FOR_AI`); anonymous callers get Next's per-IP limits as they are (URL fetch 30/min, embed 30/min, MCP proxy 120/min, text extraction 60/min, vision 10/min; summarize and extract-table their route's budget); an anonymous extraction skips the vision pass under `REQUIRE_AUTH_FOR_AI`, as Next does; signed-in limits unchanged | **Corrected while building:** Next's MCP proxy refuses anonymous callers whenever Supabase is configured (never an anonymous open relay), so agent-py serves an anonymous proxy call only on a deploy without accounts and answers `401 auth_required` elsewhere. agent-py had no vision pass, so extract's was ported (`extraction_vision.py`, `pypdfium2`); summarize and extract-table have no per-IP limit on Next either, only the sign-in gate. `/v1/url/fetch` and `/v1/extract` answered snake_case the browser never read (a live bug for `python` bookmarks): both camelCase now
| Q135 | (corrects Q125's "same prompt as today") Explain sends the conversation history, the chat model and the workspace prompt but not the enabled skills: no tools, so no web search and a popover never pauses on an approval |
| Q136 | Explain runs live in agent-py's memory log (as anonymous runs do), never in `tasks`, flagged by a run option; signed in, they still count against the user's limits and use the deploy's keys |
| Q137 | A deploy without `NEXT_PUBLIC_AGENT_PY_URL` still builds; the app shows a full-page "This deploy has no backend configured" screen pointing at the setup docs |
| Q138 | Wave 13: store v37 drops `chatBackend`; a browser that had picked `ts` / `python` / `ts-service` gets one note that chat now runs on agent-py. `profiles.chat_backend` stays until wave 15 drops it with the reshape |
| Q139 | Wave 12 is three parallel workstreams in their own worktrees — **A** signed-out calls (Q134), the `extract` dispatch, contract entries for `extract` / `mcp` / `summarize` / `url/fetch`; **B** Explain on memory-only runs (Q135, Q136), the editor key removed (Q124), the no-provider message (Q131); **C** old tasks on runs (Q126), the scheduler on (Q130) — then integration and the `/api/*` guard (Q133). It merges after the real-model smoke passes on its head (Q112), Explain included. `ts` keeps working until wave 13 | **Built:** `e2e-live/guard.ts` fails a live test on any browser request to Next's `/api/*` (the `ts` task specs and one synced-choice test opt out until wave 13); `e2e-live/next-free.spec.ts` drives a signed-out bookmark fetch, uploads signed out and in, and Explain on the default backend. The real-model smoke (Anthropic + MiniMax M3.1 Flash) passed 12/12 with Explain's ephemeral runs, signed in and out
| **Wave 13 (2026-11-28)** | |
| Q140 | `/api/csp-report` goes: reports go only to agent-py's `/v1/csp-report`; with no agent-py URL the policy carries no `report-uri`. `instrumentation.ts`, `rate-limit.ts` and `read-body-capped.ts` go with it, leaving `lib/server` as `security/csp.ts` and `security/sandbox-frame.ts` |
| Q141 | agent-py's parity fixtures are frozen as its own golden files (each with a header naming the commit it was generated at); the TypeScript generators, `scripts/gen-agent-py-parity.ts`, the editor AI parity / stream-fixture tests and the `lib/shared` modules only they used are deleted |
| Q142 | Every surface reaches only agent-py: an account-bound call without a session goes tokenless and gets agent-py's `401 auth_required` ("Sign in required"); a deploy without `NEXT_PUBLIC_AGENT_PY_URL` shows the Q137 screen (share pages too), built in this wave; the no-key mock strings go. `localUrl`, the `in-next` dispatch and `DispatchOption` go. **Built:** agent-py answers a tokenless call to an account-bound route `401 auth` (credentials missing), not `auth_required`; the client treats any 401 on a tokenless call as "Sign in required", so the user sees the same thing |
| Q143 | The Q133 check is three parts: `audit-bundle.sh` greps the bundle for every server secret's name, `AI_GATEWAY_API_KEY` included (a client package that bundles one loses its import, no exemptions); a check that Next's code reads no `process.env` outside `CSP_MODE`, `NODE_ENV`, `NEXT_RUNTIME`, `NEXT_DIST_DIR` and `NEXT_PUBLIC_*`; `stack.sh` and the Playwright configs pass Next nothing more. Splitting the shared `.env` waits for wave 14. **Built:** `ai` (the editor's chat hook) imports `@ai-sdk/gateway` at its top level, which names the gateway key; browser builds alias it to a stub with the same exports (`lib/client/stubs/ai-sdk-gateway.ts`, a test pins the exports to what `ai` imports), checked by building without the alias (the audit fails) |
| Q144 | `@supabase/ssr` stays in the browser for now (plain supabase-js would move the session to localStorage and sign everyone out once); a revisit |
| Q145 | Store v37 deletes `chatBackend` (with `chatBackendExplicit`, the in-memory `chatBackendMoved` and `mergePersistedState`); a stored `ts` / `python` / `ts-service` that survived v36 shows one note, "Chat now runs on agent-py. The backend setting was removed.", which replaces the v36 notice (one note, never two). The account menu loses its selector; `profiles.chat_backend` is neither read nor written, and stays until wave 15 |
| Q146 | Each mocked e2e spec on the old path (`ts` + `/api/tasks` or `/api/chat` mocks) is moved onto the runs fake where no runs spec covers it, deleted where one does; the PR carries the coverage map. `tasks-old-path` and `e2e/support/tasks-backend.ts` are deleted |
| Q147 | The `routes.py` scenarios and `smoke.py` steps on `/api/tasks*` are deleted (a `/v1/runs` twin added where none exists); the guard loses its `nextApi` opt-out and `tasks.spec.ts` goes; `routes.py` checks Next answers 404 on `/api/tasks` |
| Q148 | `package.json` drops every dependency only the deleted server code used (each confirmed unimported); `serverExternalPackages` empties; the PR lists them with the lockfile diff |
| Q149 | Wave 13 is three parallel workstreams in their own worktrees — **A** the client (Q145, Q142, the old task path, Explain's fallback, the no-backend screen, share pages, Q146); **B** Next's server (`app/api/**`, `lib/server` but CSP (Q140), `auth/callback` + the GoTrue allow-list, the cron + `vercel.json`, Q141, `run-tests.sh` roots, the lint / tsconfig fences, Q143, Q148); **C** the services (agent-ts + its CI job, agent-py's `/v1/chat` router + tests + codegen, Q147, the docs) — then integration. Merge is gated on every gate, the real-model smoke and the guard with no opt-outs. **Built:** the share pages moved to **B** (it deletes the server code they imported); A's no-backend screen sits in the root layout, so it covers them untouched. A fourth pass pruned the `lib/shared` / `lib/client` code only the deleted server used |
| **Wave 14 (2026-11-28)** | |
| Q150 | What moves into `apps/web`: `app/`, `components/`, `lib/`, `public/`, `tests/`, `proxy.ts`, `instrumentation-client.ts`, `next.config.ts`, `postcss.config.mjs`, `components.json`, `tsconfig.json`, `next-env.d.ts`, the mocked e2e (`e2e/`, `playwright.config.ts`) and the web-only scripts (`audit-bundle.sh`, `check-next-env.ts`, `run-tests.sh`). What spans both halves stays at the root: `packages/contract`, `services/`, `supabase/`, `config/`, `docs/`, `e2e-live/`, `docker*`, `.github`, and the repo-wide scripts (migration check, `test-db.sh`, both codegens, the runs-fixture recorder, the user-manual builders). A moves-only `git mv` commit first, path fixes after, so blame and `--follow` survive. **Built:** `eslint.config.mjs` stays at the root (one config also lints `scripts/`, `e2e-live/`, `packages/`; the fences and Next's `rootDir` point at `apps/web`); `bunfig.toml` (the test preload) moved with the app; the root gains its own `tsconfig.json` (its code + the app files `e2e-live` pulls in, via the app's aliases) and `scripts/run-tests.sh` (runs `apps/web`'s, then `scripts/` + `packages/`, each with a coverage guard). The move commit is 824 pure renames |
| Q151 | Bun workspaces: the root `package.json` is a private workspace root (`workspaces: ["apps/*"]`, one `bun.lock`); `apps/web/package.json` (`web`) owns the app's dependencies; the root keeps the cross-stack tooling (Playwright for `e2e-live`, Redocly / ajv / `openapi-typescript` for the contract, TypeScript). `packages/contract` stays files, not a package — its generated TS lands in `apps/web/lib/shared/contract/`; a real package is goal 4. **Built:** Bun 1.3 defaults a workspace to isolated installs; a root `bunfig.toml` pins `linker = "hoisted"`, so the lockfile only gains the `web` entry (no package added, removed or re-versioned). One test read `node_modules/` by a cwd path; it resolves the package now |
| Q152 | Commands keep their names from the root (`bun dev`, `build`, `check`, `check:ci`, `test`, `test:e2e`, `test:e2e:wire`, `audit:bundle` delegate into `web`); `cd apps/web && bun dev` works too. CI job names don't change, so branch protection is untouched |
| Q153 | `config/` stays at the root; the web app imports it through a `@config/*` → `../../config/*` alias, with `turbopack.root` at the repo root so Next bundles a file outside its folder. A test pins that the web app and agent-py read the same file. **Built:** pinned on both sides — the web test checks the bundled catalog equals the root file and `apps/web` keeps none; agent-py's checks `find_models_config()` is the file the web alias names (both fail on a drifted copy) |
| Q154 | `.env` splits in two: `apps/web/.env` (`NEXT_PUBLIC_*`, `CSP_MODE` — the Q143 allowlist) and `services/agent-py/.env` (everything else); a value both need is kept by each side (`NEXT_PUBLIC_SUPABASE_URL` / `SUPABASE_URL`). `.env.example` splits the same way. agent-py's `env_file` resolves from its own folder, not the start directory; compose's `env_file` points at it. Neither side reads the root `.env`. **Built:** `AGENT_PY_ENV_FILE` (empty → no file) added: `services/agent-py/.env` never existed before, so agent-py's suite and the e2e agent-py read nothing; with real keys now in it, the suite's conftest and both e2e stacks set it empty |
| Q155 | `bun run env:split` migrates an existing root `.env`: sorts each key by the Q143 allowlist into the two files, refuses to overwrite either, never prints a value. Both apps refuse to start while a root `.env` exists, naming the command; `stack.sh`'s refusal moves to the two new files. **Built:** a root `.env.local`'s web keys go to `apps/web/.env.local`; its other keys are reported by name and not written (agent-py never read `.env.local`). The refusals cover `.env` and `.env.local` (`next.config.ts` via `apps/web/scripts/root-env.ts`, agent-py's `create_app`); `stack.sh` also refuses each app's own file |
| Q156 | `e2e-live`'s four `STORE_VERSION` imports re-point at `../apps/web/lib/...` — a whole-stack suite may reach into the app; no shim |
| Q157 | A web deploy setup (a Dockerfile on Next's `standalone` output, a `web` compose service) is out of scope — a follow-up for goal 2 |
| Q158 | One sequential build, no parallel workstreams (a move conflicts everywhere): moves-only commit → path fixes until every gate passes → the `.env` split → docs. Gates as before plus the root-`.env` refusal and `cd apps/web && bun dev` on its own |
| **Wave 15 (2026-11-29)** | |
| Q159 | (narrows Q27) The reshape is the renames only: `tasks` → `runs`, `task_events` → `run_events`, `task_jobs` → `run_jobs`. The background-only columns (`goal`, `step`, `max_steps`, `checkpoint`, the child counts, `answered_question_ids`, `research`) stay plain columns, kept per mode by the row-shape check — agent-py is their only reader and reads them as columns; a jsonb `input` or a side table buys nothing. `task_schedules` keeps its name (it schedules tasks, the user's word), and so does `conversation_id` (background rows' FK to their conversation, for the cascade) |
| Q160 | The same migration drops what nothing uses: `profiles.chat_backend` (Q138, Q145; generated types updated) and `task_events` from the `supabase_realtime` publication (no subscriber since the tasks panel reads `/v1/runs`) |
| Q161 | Names follow one rule: a **run** is a row, a **task** is the chain (root run + resumes + sub-agents). Tables `runs` / `run_events` / `run_jobs`; `run_events.task_id` and `run_jobs.task_id` → `run_id`; `runs.parent_task_id` → `parent_run_id` (the API's name). `project_tasks.task_id` stays (a card links a task; the browser writes it). Row-level functions take the run name (`enqueue_task_job` → `enqueue_run_job`, the `tasks_*` trigger functions → `runs_*`); task-level ones keep theirs (`cancel_task`, `mark_task_delivered`, `create_task_run`, `task_current_run_id`, `task_run_is_current`, `lock_user_tasks`, `create_scheduled_task`). Every index / constraint / policy / trigger named `tasks_*` → `runs_*`, `tasks_one_live_resume` and `tasks_answer_applied` included (agent-py's 409 mapping follows; wire codes unchanged). agent-py renames its SQL and the identifiers that name the tables, not every `task_id` **Built:** parameter names stay (`p_task_id`), so no signature changes. The advisory-lock key `hummingbird.tasks:<user>` in `private.lock_user_tasks` stays (a task-level lock). The two trigger messages that named the table (`runs.status % -> %`, `runs.mode and runs.thread_id are immutable`) were renamed too; nothing matches on them. agent-py's `ClaimedJob.task_id` and the poller's `task_id=` log field stay (the worker runs tasks); database rows are read by their new keys (`row["run_id"]`) |
| Q162 | Clean cutover, no compatibility views: stop agent-py, migrate, start the new agent-py (the existing "no older agent-py running" rule). Nothing else reads the tables since wave 13; rows carry over untouched |
| Q163 | One migration, `0052_runs_rename.sql`: rename every table / column / index / constraint / policy / trigger; drop and recreate every function that names the old tables (renamed where Q161 says, grants re-applied); drop `profiles.chat_backend` and the realtime entry; earlier migrations untouched. Proven by a red-first catalog test (no old table or column name left in `public` / `private`, function bodies included) and an upgrade test (a populated 0051 database — chat run, paused task with a child, queued job, events — migrated, then read back through agent-py's store and runs API). Supabase types regenerated; `e2e-live`'s fakes, routes and smoke follow **Built:** renamed functions are `ALTER FUNCTION … RENAME`d first, then replaced, so grants and settings carry over without re-granting. The replaced bodies are 0051's own (`pg_get_functiondef` of a database at 0051) with names changed in code only, strings and comments untouched. The upgrade test runs as `bun run test:db:upgrade` (`TEST_DB_LAST_MIGRATION=0051` in `scripts/test-db.sh`, the rest listed in `AGENT_PY_TEST_DB_PENDING`; skipped under plain `test:db`) and as its own step of the `agent-py-db` CI job. The tests that undid and re-applied 0045–0048 by hand (`test_migration_0045_pg.py` whole; the upgrade tests of 0046–0048) are retired: their migration files name the old tables. Their rules on a migrated database stay tested. Supabase types edited by hand as in earlier waves (no Supabase CLI here) |
| Q164 | One sequential build: the catalog and upgrade tests red → the migration → agent-py until `test:db` passes → `e2e-live` and generated types → docs (CLAUDE.md's task-table passage, the Supabase docs). Usual gates, plus: the contract and generated API types don't change, and the real-model smoke passes on the head |
| Q165 | Wave 16 clears what waves 13–15 left pointing at removed things, one wave, one PR: the contract's "Mirrors `app/api/…`" descriptions and `tasks.status` (and agent-py's route docstrings that say the same), the CSP's dead origins, and stale docs (`VERIFY-agent-tasks.md`'s `/api/tasks`, `SUPABASE_SETUP.md`'s table count and "three SQL files", CLAUDE.md's tokenless `auth_required`, the MCP revisit's `lib/server/mcp/`). **Built:** routers say "Ported from `app/api/…`", explained once in `routers/__init__.py`; the other modules' "port of `lib/server/…`" history notes stay (about 190 lines, history, not claims). Also fixed: old run-table names wave 15 left in agent-py prose (`tasks_ended`, `task_events`, the app description's `task_jobs`) |
| Q166 | The CSP drops Supabase `wss` (no Realtime subscriber since wave 13; 0052 left the publication empty of run tables) and `NEXT_PUBLIC_API_BASE_URL` (read by nothing but the CSP builder) — from `csp.ts`, `apps/web/.env.example`, the docs and the user manual. Supabase `https` stays (auth, PostgREST, Storage). Red first in `csp.test.ts` |
| Q167 | The contract's descriptions say what each endpoint does, not which deleted route it mirrors; no shape changes, version 0.8.0 → 0.8.1, generated outputs regenerated |
| Q168 | Gates as usual except the real-model smoke (no run, database or model path changes) |
| Q169 | Out of wave 16, each its own decision afterwards: Q157's web Dockerfile, Q97's required e2e-live check (around 8 Dec), Phase 6 and the revisits |
| Q170 | Q97 stands: on or after 8 Dec, if every `e2e-live` run since 28 Nov is green, the owner is asked once, then `e2e-live` joins `dev`'s required checks. Nothing changes before |
| Q171 | Wave 17 is Q157's web deploy setup, one PR: `output: "standalone"`, `apps/web/Dockerfile` (repo-root context, like agent-py's), a `web` compose service behind the Caddy `proxy`, and a CI job that builds the image and runs it. `NEXT_PUBLIC_*` are baked at build (build args); `/` for the agent-py URL is what lets one image serve every environment. `CSP_MODE` stays runtime. README "Same-origin backend" gains the container path. **Built:** the standalone output is switched on by `NEXT_OUTPUT=standalone` (the image sets it; local builds keep `next start`), so `check-next-env` allows `NEXT_OUTPUT`. The proxy's Next upstream is `WEB_UPSTREAM` (default `bun dev` on the host), so the container path is `WEB_UPSTREAM=web:3000 docker compose up --build proxy web agent-py`; `web` is in a compose profile. The image's context is an allowlist (`apps/web/Dockerfile.dockerignore`) and copies `bunfig.toml`, since without the hoisted linker `highlight.js` (imported, only a transitive dependency) doesn't resolve. `scripts/web-image-smoke.sh` is the CI job `web-image` |
| Q172 | Wave 17's first commit fixes this plan's stale lines: the status line, the backend-switch revisit (the switch is gone, Q122), the wave 17 row |
| Q173 | Phase 6 stays unscheduled. After wave 17 and Q170 this plan is done; each Phase 6 item (harness trials, a TypeScript backend, the revisits) gets its own plan when the owner picks it up |
| Q174 | The MCP 2026-07-28 revisit is checked now as research only, beside wave 17: `docs/RESEARCH-mcp-2026-07-28.md`, no code change; a real break becomes its own decision. **Found:** sessions and resumability are tolerated, but 2026-07-28 also drops the `initialize` handshake, so a server that speaks only that revision refuses agent-py (a generic `502 mcp_upstream_error`); 2025-era and dual-era servers work. The `mcp` pin has no `<2` bound |
| Q175 | `mcp>=1.27.2,<2`: the 1.x API agent-py calls is gone in 2.x, so an accidental lock upgrade can't quietly break MCP discovery. The lock moves only by the specifier |
| Q176 | The move to `mcp` 2.x (the only way to reach servers that speak only 2026-07-28) gets its own plan, `docs/PLAN-mcp-sdk-v2.md`, when the owner picks it up. Until then: the user manual's MCP page says those servers aren't supported, and `mcp.proxy_failed` logs the upstream HTTP status (a hint on a 400); the response body stays generic |
| Q177 | `highlight.js` is declared in `apps/web/package.json` (`~11.11.0`, `lowlight`'s range; no package moves): `components/code-highlight.tsx` imports it |
| Q178 | A one-off cloud routine on 8 Dec reports whether every `e2e-live` run since 28 Nov is green; it changes nothing, the branch protection waits for the owner (Q170) |

## Run contract (v1)

Copies published designs: events and start input from **AG-UI 1.0**,
the run resource and replay model from the **LangChain Agent Protocol**,
the replay cursor from **OpenAI Responses background mode**. Our own
additions are marked ✚.

| Operation | Shape |
|---|---|
| Start | `POST /v1/runs` — body is AG-UI `RunAgentInput` (`threadId`, `runId`, `messages`, `tools`, `context`, `state`, `resume`, `forwardedProps`); ✚ `mode: interactive \| background` and our other options ride in `forwardedProps`, because `RunAgentInput` is a closed schema (no body means interactive). Interactive → `200` + SSE stream; background → `202 { runId, status }`. **The client mints `runId`** (AG-UI rule); a repeated `runId` is an idempotent retry, not a new run. Anonymous runs also return `runToken` |
| Rejoin ✚ | `GET /v1/runs/{id}/events?after=<seq>` (SSE). The sequence number rides in the SSE `id:` field (AG-UI consumers ignore it; our hook reads it). Past the compaction point the stream sends a `gap` (`CUSTOM` event) followed by `MESSAGES_SNAPSHOT` |
| Status | `GET /v1/runs/{id}` → `{ status: queued \| running \| interrupted \| succeeded \| failed \| cancelled, openInterrupts, result, parentRunId }` |
| Interrupt / resume | Run ends with `RUN_FINISHED { outcome: { type: "interrupt", interrupts: [...] } }`; the answer is a new `POST /v1/runs` on the same thread with `resume[]` covering every open interrupt (Q24) |
| Cancel | `POST /v1/runs/{id}/cancel` — idempotent; the stream closes with `RUN_FINISHED { outcome: cancelled }` |
| List ✚ | `GET /v1/runs?threadId=&status=&parentRunId=&pageToken=` (A2A-style token paging); the tasks panel reads threads from here |
| Sub-agents | Inline in the parent's log as AG-UI `SUBAGENT_*` events; `parentRunId` only for sub-agents that run as separate background runs |

**Long-run data model (Q27, reached in Phase 5).**

| Today | Long run |
|---|---|
| `conversations` | stays the thread |
| `tasks` | `runs`: one row per run, interactive or background — `mode`, `thread_id`, `parent_run_id`, previous run in the thread, status, timestamps |
| `task_events` | `run_events`, numbered per run |
| `task_jobs` | `run_jobs`, the queue for background runs only |
| background-only columns (`goal NOT NULL`, `step`, `max_steps`) | a `mode`-specific `input` jsonb or a small side table for background tasks |

Table renames are atomic metadata changes in Postgres; a short-lived view
covers any outside reader of the old names.

No published protocol defines replay from an event offset (AG-UI
explicitly can't re-enter a stream; A2A warns clients may miss updates;
LangGraph's Agent Server keeps 2 minutes), so the numbered, persisted
event log is ours — generalised from today's `task_events`.

## Phases

Each phase ships as small PRs; nothing is removed until its replacement
has shipped behind the existing per-account backend switch.

0. **Foundations** — `packages/contract` skeleton + codegen + drift check
   + conformance harness; fix the two endpoints the client already
   dispatches remotely but no service implements (`/v1/extract-table`,
   `/v1/files/refresh-url`); decouple + freeze agent-ts; local
   same-origin reverse proxy.
1. **Plain endpoints to agent-py** (no run model needed): share
   create/revoke + public read (share pages fetch it), schedules CRUD +
   an agent-py scheduler loop replacing the Vercel Cron, embed, memory
   extract, csp-report. Proves the contract pipeline on low-risk routes.
2. **Run model in agent-py** — numbered run event log with compaction +
   in-memory log for anonymous runs; internal event model + AG-UI
   encoder; harness-adapter interface with today's agent loop as the
   first adapter; background tasks become threads of runs.
3. **Frontend switches** — `@ag-ui/client` hook for chat behind a new
   "agent-py (runs)" backend option (Q33); then the tasks panel onto
   threads/runs (Q38). In parallel, the backend catches up with the Next
   chat route's features (Q32).

   **Backend catch-up (Q32).** Wave 4b-D sent image / document
   attachments, reasoning effort and generated images (`tool_image`) on
   runs. Still to do before Phase 5:
   - [x] attached-file context as Next builds it — the text budget across
     files, and the meta notes for RAG-mode files ("available via
     `searchFiles`") instead of dropping them (5b-B: `runs/context.py`,
     pinned to Next's renderer by a shared fixture; signed-in files go by
     id, images included, Q44)
   - [x] MCP resources and URL bookmarks as attachments (5b-B; every
     attachment taints the turn)
   - [x] local MCP servers (browser-held credentials) — wave 5b-D:
     `runs/local_mcp.py` (interactive runs; background refused, Q42),
     `MCP_ALLOW_PRIVATE_HOSTS` in agent-py
   - [x] code interpreter — `runCode`, `sandboxFiles`, `code_result`
     parts (wave 8: `code_sandbox/`, `tools/run_code.py`; registered
     where the startup check passes, Q92)
   - [x] reference image for image generation
   - [x] `localFilesOnly` for generated images
   - [x] citation checks
   - [x] memory — the per-conversation opt-out, facts in the prompt, the
     remember / forget tools
   - [x] the per-IP image-generation budget
   - [x] reasoning effort and the attachment checks in the background
     executor (5b-A: `reasoningEffort` → extended thinking; a background
     start refuses `attachments`, Q49, and its message parts go through
     the same `check_attachments` as an interactive one)
   - [x] background runs on `/v1/runs`: resume carries the answers into
     the executor (Q41, 0043); starts keep `workspaceId`, `requireApprovalFor`,
     research mode and the allowed MCP servers (shipped in 5b-A; unsafe
     until 5c, see "Background executor bugs")
   - [x] `auto` model routing, so Auto can return to the agent backends
   - [x] MCP Apps — wave 5b-D (`mcp_tools.build_mcp_tool`, cloud and
     local servers)
   - [x] the per-IP web-tool window
   - [x] RAG-mode files: `searchFiles` needs a file id no prompt carries —
     check whether it works on Next before porting (it didn't: Q47 — the
     header now says `fileId: …` on Next and runs, and the RAG / truncation
     notes name it)
4. **Editor AI to the backend** (Q23) — wave 9: `/v1/ai/command` +
   `/v1/ai/complete` on agent-py (Q101–Q105), the document rendered in the
   browser (`components/editor/ai/`), the prompts in
   `lib/shared/editor-ai/` with agent-py's port pinned by a parity
   fixture. Found while porting: on ai@5 the Next route's free-text
   prompts, comments and multi-cell edits all failed (`Output.choice` /
   `Output.array` don't exist in v5) — fixed in the route.
5. **Removal** — all Next API routes, AI/admin keys from the frontend
   env, the old `/v1/chat`, agent-ts's old routes, the server session;
   move the Next app into `apps/web`; rename and reshape the run tables
   into the long-run model (Q27).
6. **Later, separately** — harness trials (deepagents, Claude Agent SDK)
   as adapters; a TypeScript backend against the conformance suite; the
   revisits (Supabase Q3, same origin Q21, A2A Q14).

## Execution waves

| Wave | Parallel work | Depends on |
|---|---|---|
| 1 (Phase 0) | **A** contract foundation · **B** the two missing remote endpoints · **C** agent-ts decoupling + freeze · **D** reverse proxy + docs | — |
| 2 (Phase 1) | **A** flat `{code, message}` error envelope in agent-py (drop the spec's legacy `{detail}` variant) · **B** sharing (create / revoke / public read; share pages read from the backend when one is configured) · **C** schedules CRUD + an env-gated agent-py scheduler loop (safe alongside the Vercel Cron: same guarded `next_run_at` claim) · **D** embed + memory extract + csp-report | Wave 1 merged |
| 3a (Phase 2) | one agent, sequential: the runs operations in `packages/contract`; the internal-event → AG-UI mapping; the `tasks` migration (Q27) with every old reader limited to background runs; the Python interfaces 3b codes against (event log, encoder, harness adapter, run repository) | Wave 2 merged |
| 3b (Phase 2) | **A** AG-UI encoder + stream mechanics (seq in SSE `id:`, replay, `gap` + `MESSAGES_SNAPSHOT`, in-memory log for anonymous runs, compaction) · **B** runs API (start with idempotent client `runId`, status, cancel, list, `runToken`) + conformance cases · **C** harness-adapter interface with today's loop as the first adapter; chat emits internal events | Wave 3a merged |
| 4a (Phase 3) | one agent: the "agent-py (runs)" option + store migration v35; `@ag-ui/client` / `@ag-ui/core`; `lib/client/runs/` — transport (start, rejoin from a cursor, cancel, run-token storage) and the pure AG-UI → store step tested on recorded streams; the interfaces 4b codes against | Wave 3b merged |
| 4b (Phase 3) | **A** hook into `use-chat-send` (send, Stop → cancel, reload → rejoin, memory taint, sync hold) · **B** chat answer cards + resume (Q35) · **C** Playwright smoke (Q39) · **D** backend catch-up, first slice: image/document attachments, reasoning effort, generated images/files from the native harness | Wave 4a merged |
| 5a (Phase 3) | one agent, the seams: every new run option in the contract (0.4.0) and through agent-py's run input; prompt-section and toolset-contributor hooks in the native harness; a per-run context slot that works for anonymous runs; `mcp_app` on tool results; the citation verifier client in a shared module; the matching `build-input.ts` fields passed on send and resume. Plus the Q43 trial findings ([`TRIAL-code-interpreter-on-agent-py.md`](TRIAL-code-interpreter-on-agent-py.md)) | Wave 4 merged |
| 5b (Phase 3) | **A** background runs (Q41 resume + 0043 mutual exclusion, start parity, research mode Q46, the Q49 refusal, skills / reasoning effort in the executor, Q48, Run progress fields, early pending question) · **B** context on runs (file budget + notes with ids Q47, MCP resources, bookmarks as taint, cloud files by id Q44) · **C** memory, citation checks, reference image, `localFilesOnly`, per-IP limits, `auto` · **D** local MCP (Q42/Q45), `MCP_ALLOW_PRIVATE_HOSTS`, MCP Apps | 5a |
| 5c (Phase 3) | the database CI job, then **A** backend (migration 0045; executor, provider, barrier, both cancel paths, runs router; Q55–Q60, background Q51) · **B** frontend (child answer card, reload, cancel, task models, schedule notice). Ends with an end-to-end check: Postgres, the real worker and a scripted model server, driven through the UI | Wave 5 merged |
| 6 (Phase 3) | the tasks panel onto runs (Q38, Q59 children's answers on runs, Q61, Q69–Q74); also: a Stop just before an ordinary chat tool call is honoured, background runs use `run_answer_applied` | Wave 5c merged (#303–#305) |
| 7 (Phase 3) | wave-6 gaps: images never as temporary links (Q86), images in a run's result (Q87), refusal hints (Q88), inert collapsed panels (Q89), leftovers (Q90) | Wave 6 merged (#306) |
| 8 (Phase 3) | the code interpreter on runs (Q92–Q95), the real-model and sandbox smokes (Q96) | Wave 7 merged (#307) |
| 9 (Phase 4) | the editor's AI on agent-py (Q101–Q105), asymmetric Supabase tokens (Q106), housekeeping (Q107) | Wave 8 merged (#308) |
| 10 (Phase 3) | provider parity: every catalog model on agent-py through its route (Q114–Q118), `GET /v1/models` (Q119); starts with the provider probe (Q120) | Wave 9 merged (#309) |
| 11 (Phase 3) | "agent-py (runs)" the default (Q110), the switch synced on `profiles` (Q111), gated on the real-model smoke (Q112) | Wave 10 merged |
| 12 (Phase 5) | **A** signed-out calls on agent-py (Q134), `extract` dispatch, contract entries · **B** Explain on runs (Q135–Q136), the editor key removed (Q124), the no-provider message (Q131) · **C** old tasks on runs (Q126), the scheduler on (Q130); then the `/api/*` guard (Q133) | Wave 11 merged (#311) |
| 13 (Phase 5) | removal (Q122, Q129, Q132, Q138, Q140–Q149): **A** the client · **B** Next's server · **C** the services | Wave 12 merged (#312) |
| 14 (Phase 5) | the Next app into `apps/web` + the `.env` split (Q150–Q158), one sequential build | Wave 13 merged (#313) |
| 15 (Phase 5) | the table reshape (Q27) | Wave 14 merged |
| 16 (Phase 5) | leftovers (Q165–Q169): the contract's wording, the CSP's dead origins, stale docs | Wave 15 merged (#315) |
| 17 (Phase 5) | the web image (Q171): standalone output, `apps/web/Dockerfile`, a `web` compose service, a CI job | Wave 16 merged (#316) |
| 18 (Phase 5) | follow-ups (Q175–Q177): the `mcp` pin, the upstream status in the MCP proxy log, `highlight.js` declared | Wave 17 merged (#317) |

Each wave merges into one integration branch and ships as one PR
against `dev`.

**Wave 5b hooks (left by 5a).** Contract 0.4.0's run options are parsed
into `RunOptions` (`services/agent-py/src/agent_py/runs/options.py`);
local MCP credentials arrive in `RunInput.local_mcp_credentials`
(`runs/credentials.py`). Each workstream plugs into the native harness
by adding entries to `runs/harness_hooks.py` (its docstring has the
table): **B** a prompt section + taint seed in `runs/context.py`; **C**
prompt sections (memory, remix) and a tool contributor (remember /
forget), the `resolve_model` hook (`auto`), the `post_success` hook
(citations, over `verify_client.py`), and the per-IP budgets through
`NativeHarness(consume_budget=…)` → `RunToolContext.consume_budget`;
**D** a tool contributor for local MCP and `ToolInvocationResult.mcp_app`
for MCP Apps; **A** the background executor (`run_input.background_checkpoint`
already carries `allowedMcpServerIds` and `reasoningEffort`). The exact
spots are marked `TODO(5b-A|B|C|D)`; the client side passes the new
fields through `lib/client/runs/build-input.ts` on send and resume.

## Background executor bugs (wave 6 survey, 2026-11-22)

Read from the code at #302; the first twelve were also checked by hand.

**Wave 5c, backend**

- A UI schedule has no model, so the executor runs its stub and reports done. *(fixed, 5c-A)*
- The default model (and every non-Anthropic one, and `auto`) fails in the worker. *(fixed, 5c-A)*
- With several tool calls where one is gated (or a spawn), the others never get results. *(fixed, 5c-A)*
- A respond without `approved` runs the gated tool. *(fixed, 5c-A)*
- Cancelling a child skips the join barrier, so the parent waits forever. *(fixed, 5c-A)*
- A pause write can overwrite a cancel. *(fixed, 5c-A)*
- A failed resume frees the slot, so an approved tool can run twice. *(fixed, 5c-A)*
- The 0043 marker is per task, so a second question is blocked forever. *(fixed, 5c-A)*
- `create_run` resumes a run cancelled after the API's check. *(fixed, 5c-A)*
- A run reads `queued` while it executes. *(fixed, 5c-A)*
- Omitting `mode` skips the child / background resume checks. *(fixed, 5c-A)*
- A background resume can't narrow the MCP allow-list (Q51). *(fixed, 5c-A)*
- After an answer, a spawn settles "done" with no children and no result. *(fixed, 5c-A)*
- An empty spawn hangs the parent; a spawn bypasses `requireApprovalFor`. *(fixed, 5c-A)*
- Superseded questions stay in `openInterrupts` after a reclaim. *(fixed, 5c-A)*
- A gate changed while paused makes even Decline fail. *(fixed, 5c-A)*
- A failed enqueue leaves a queued orphan that holds the resume slot. *(fixed, 5c-A)*
- The respond path doesn't bind the tool ledger. *(fixed, 5c-A)*
- Background runs drop `document` parts that the API accepted. *(fixed, 5c-A)*
- A second spawn round re-feeds the first round's children. *(fixed, 5c-A)*
- Cancel and settle take their row locks in opposite orders. *(fixed, 5c-A)*
- An interrupted background run has no `finishedAt`. *(fixed, 5c-A)*

**Wave 5c, frontend**

- A child's question has no answer card. *(fixed, 5c-B; the wire codec also dropped every `ui-part` question)*
- A reload loses a paused task's question, plan and children. *(fixed, 5c-B: replay from 0; Realtime waits for the replay, side effects run once per browser)*
- Cancel leaves the task showing Running, and a run ended without a
  terminal event is reconnected to forever. *(fixed, 5c-B)*
- Task launches offer models the worker can't run. *(fixed, 5c-B)*

**Found while checking 5c end to end (not 5c's)**

- A fresh browser's default workspace has the id `"default"`, not a uuid,
  so its first upload after sign-in fails (`22P02`) and the sync queue
  drops the ops: that browser's data never syncs, and tasks (which need a
  synced conversation) can't start. Separate PR.

**Wave 6**

- Realtime arriving ahead of the replay drops events. *(fixed, wave 6: `use-task-run.ts`)*
- Two tabs both write the result; the single saved pointer is clobbered. *(fixed, wave 6: derived ids, delivered once, Q70/Q77)*
- A second launch orphans the running task. *(fixed, wave 6: the launch guard, bug 1)*
- A research result lands in the workspace active when it finishes. *(fixed, wave 6, bug 2)*
- Scheduled results never reach their conversation. *(fixed, wave 6, Q73)*
- Background prompts carry no file id for `searchFiles`. *(addressed, wave 6: the prompt no longer asks for it, Q71)*
- Resending a task turn makes it a chat turn. *(fixed, wave 6: `Message.taskTurn`, local, Q83)*
- A 4096-token step cuts a report and reports done. *(fixed, wave 6, bug 13)*
- A long watch dies on an expired token; idle watchers can starve the pool of 4. *(fixed, wave 6: bug 19, a pool of 10)*
- A board task can start before its conversation has synced. *(fixed, wave 6: waits for the sync queue, bug 5)*
- A parent spawning on its last step ignores the children's results. *(fixed, wave 6, Q81)*
- No stale / no-worker reconciler for runs. *(fixed, wave 6: `runs/reconcile.py`)*
- To settle with one live model call: whether resent `parsed_output` /
  null `system` payloads are rejected. *(guarded: agent-py strips both,
  checked against the SDK's request types; the live call passed in
  Q65's smoke on 2026-11-26)*

## Revisit later

- **Supabase** as the platform (Q3).
- **Same origin** vs a separate API origin (Q21).
- **A2A** at the backend edge (Q14).
- **A static frontend** (Q128): a static export with a hash-based CSP instead of the per-request nonce, so the frontend needs no server.
- **MCP 2026-07-28** — checked (Q174, [`RESEARCH-mcp-2026-07-28.md`](RESEARCH-mcp-2026-07-28.md)):
  servers that speak only that revision refuse agent-py's 1.x SDK client;
  reaching them means moving to `mcp` 2.x.

## Sources (protocol research, 2026-11-21)

- AG-UI 1.0: <https://docs.ag-ui.com/introduction>,
  run input <https://docs.ag-ui.com/spec/draft/basic/run-input>,
  HTTP/SSE transport <https://docs.ag-ui.com/spec/draft/basic/transports/http-sse.md>,
  interrupts <https://docs.ag-ui.com/concepts/interrupts>
- LangChain Agent Protocol: <https://github.com/langchain-ai/agent-protocol>;
  Agent Server join-stream <https://docs.langchain.com/langsmith/agent-server-api/thread-runs/join-run-stream.md>
- A2A 1.0: <https://a2a-protocol.org/latest/specification/>
- OpenAI background mode: <https://developers.openai.com/api/docs/guides/background>
- Claude Managed Agents events: <https://platform.claude.com/docs/en/managed-agents/events-and-streaming>
- deepagents AG-UI: <https://docs.langchain.com/oss/python/deepagents/ag-ui>
- Claude Agent SDK streaming: <https://code.claude.com/docs/en/agent-sdk/streaming-output>
