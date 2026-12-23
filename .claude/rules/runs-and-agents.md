---
paths:
  - "services/agent-py/src/agent_py/runs/**"
  - "services/agent-py/src/agent_py/routers/**"
  - "services/agent-py/src/agent_py/editor_ai/**"
  - "services/agent-py/src/agent_py/{agent_ids,model_allowlist,model_routes}.py"
  - "services/agent-py/harness_eval/**"
  - "packages/contract/**"
  - "config/**"
  - "apps/web/lib/client/runs/**"
  - "apps/web/lib/client/hooks/use-run-agent.ts"
  - "apps/web/lib/shared/{run-agents,served-models,models}.ts"
  - "apps/web/lib/shared/runs/**"
  - "apps/web/components/editor/ai/**"
---

# Models, runs, agents and the editor AI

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
