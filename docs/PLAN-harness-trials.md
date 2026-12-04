# Plan: harness trials

Status: **Waves 1 (#320), 2 (#321), 3 (#322), 4 (#328), 5 (#330), 6 (#329), 7 (#331) and 8 (#332) merged, H34–H37 accepted (the first comparison waits on the owner's scope and budget, H34); wave 9 (the native agent's id `standard` → `native`, the agents' labels, H38) on branch `harness-w9-native`.** Decided in a design
interview on 2026-12-01 (H1–H22 below). Research:
[`RESEARCH-harness-trials.md`](RESEARCH-harness-trials.md). This is Phase 6's
"harness trials" item of [`PLAN-frontend-backend-split.md`](PLAN-frontend-backend-split.md).

## Goal

Add **second harnesses** behind agent-py's `HarnessAdapter` seam
(`services/agent-py/src/agent_py/runs/harness.py`) for some kinds of work,
while chat keeps the native harness: LangChain **`deepagents`** and the
**Claude Agent SDK**. A user picks one per chat from an **Agent** control
next to the model picker; agent-py runs it; the frontend never learns what
runs (Q8). An evaluation compares them with the native harness, and each is
kept, extended or dropped on its results.

```
browser ──POST /v1/runs { forwardedProps: { model, agent } }──▶ agent-py
                                                                  │ agent → harness
                                       ┌──────────────┬───────────┴──────────┐
                                     "native"       "deep"             "claude-sdk"
                                  native harness   deepagents          Claude Agent SDK
                                  (chat_loop)      (LangGraph,         (Claude Code
                                                    in process)          subprocess)
                                       └──────── internal events ─────────────┘
                                                       │ RunEmitter → run log → AG-UI
```

## Decisions

| # | Decision |
|---|---|
| H1 | The trial adds a **second harness for some kinds of work**; chat stays on the native harness. Replacing it would be a separate decision |
| H2 | A deploy setting lists the agents a deploy offers (default: only the native one); which models offer which agent is catalog data |
| H3 | **Interactive runs only** for the trials. A background run asking for a trial agent is refused with a clear error; background support is a later wave if a trial wins |
| H4 | Must have: streamed text, the backend tools (web search, web fetch, image generation, file search), approvals and `askUser` with resume, cancel. Nice to have: MCP, attachments, thinking. A feature an agent can't do fails the run clearly (`Failed("unsupported")`) rather than silently doing less |
| H5 | Judged by a fixed evaluation script (about 10–15 tasks, real models: latency, token cost, steps, transcripts; the owner judges quality), then daily use |
| H6 | Ships to `dev` behind the setting, default off, as normal waves (red tests first, gates, the conformance suite against each agent); removable in one PR |
| H7 | **Both** candidates: `deepagents` and the Claude Agent SDK |
| H8 | For planning-heavy, multi-step work **and** as a general-chat alternative |
| H9 | Each harness saves its pause/resume state in the run's opaque `checkpoint` (Q31) — a small custom checkpointer (deepagents) or session store (Claude SDK); no new tables |
| H10 | deepagents keeps its planning (→ the `plan` event), in-process sub-agents (→ inline `handoff` enter/exit) and virtual files (in run state, no disk) |
| H11 | `anthropic` is bumped in its own wave first; each harness is an optional extra with every version pinned exactly, imported only when enabled. `deep` is in the default image; `claude-sdk` (its bundled CLI is ~367 MB, the image ~670 MB → ~1.24 GB with `deep`) is opt-in via `AGENT_PY_EXTRAS` (`--build-arg AGENT_PY_EXTRAS="deep claude-sdk"`; owner, 2026-12-03) — listing it in `RUNS_AGENTS` on an image without it stops the service at boot |
| H12 | Agents offered on Sonnet 4.6, Haiku 4.5, the Minimax models and the DeepSeek models, at first |
| H13 | The browser shows an **Agent** dropdown next to the model picker (Standard / Deep agent / Claude SDK) and sends `forwardedProps.agent` (additive contract change). `GET /v1/models` lists each model's agents; the dropdown follows it. Default: Standard |
| H14 | A direct **`deepseek`** provider (`DEEPSEEK_API_KEY`, DeepSeek's Anthropic-format endpoint), first for `deepseek/*`, the gateway as fallback |
| H15 | Wave order below |
| H16 | Concurrent Claude SDK sessions are capped by `CLAUDE_SDK_MAX_SESSIONS` (agent-py `.env`; default 4, H24); past it `503 harness_busy` |
| H17 | Wave 1 moves to **`anthropic` 1.17.0** (still API version `2023-06-01`). 2.x (API version `2026-10-21`: no `temperature`, keys as `Authorization: Bearer`, one credential per client, the new version header at every Anthropic-format provider) is its own later wave, after a live check of each provider |
| H18 | Claude SDK pause/resume: a spike first. Keep parallel tool calls wherever possible — the non-gated calls of a batch run as usual; a gated call resumes exactly through the `defer` hook where the SDK allows it, else its answers come back as a user message |
| H19 | A stored harness state is capped (`RUNS_CHECKPOINT_MAX_BYTES`, agent-py `.env`, default 10 MB); past it the run fails with `checkpoint_too_large` |
| H20 | DeepSeek: `deepseek/deepseek-v4-flash` routes to the direct provider (`deepseek-flash`), the gateway as fallback; add `deepseek/deepseek-v4-pro` |
| H21 | Minimax: drop M2.7's direct route (the Anthropic-format endpoint serves only M3.1-Flash and M3) unless a live call proves it; keep `MINIMAX_CN_BASE_URL`; no international provider yet |
| H22 | Known `langchain-anthropic` issues with DeepSeek (text before tool results; a stream without `message_stop`) are evaluation findings, not blockers |
| H23 | Claude SDK, two or more gated calls in one turn: write the answers into the stored transcript for every pending call but the last, then resume (exact; the spike showed it, also on MiniMax). The transcript is the CLI's undocumented format, so: the SDK pinned exactly, a golden edit-and-resume test against that pin, an automatic fallback to "answers as a user message" when the transcript isn't as expected, and a rejected-approval resume tested before relying on it |
| H24 | The Claude SDK session cap defaults to 4 (the spike measured ~225 MB and ~0.5 s startup per live session) |
| H25 | Each Claude SDK session runs with the CLI's non-essential network traffic off and bundled skills off; thinking follows the chat's reasoning effort (off unless asked — the CLI's default is on). Wave 6 checks a session still works with that traffic off |
| H26 | A resume runs on the **paused run's agent**, whatever it names: the stored state belongs to that harness. That agent no longer served → `400 agent_unavailable` |
| H27 | The model is one setting for every chat, the agent is per chat. While a chat's model doesn't offer its agent, the chat runs Standard with a note but **keeps its choice**, back once the model offers it again |
| H28 | A model stream is complete at its `message_stop` **or** a `message_delta` carrying a stop reason; only one with neither (cut mid-content) fails. Send one test chat through a provider when its key is first added (the gateway, OpenRouter and Ollama aren't checked live) |
| H29 | A `deep` resume continues only from the paused run's stored LangGraph thread. Without it (none stored, an anonymous run's state expired, another harness's) the resume fails `invalid_state` ("send the message again") rather than rebuilding the turn from the browser's history as the native harness does. The browser's history is not re-read on a resume: the thread is the state |
| H30 | Claude SDK input: each run is a fresh CLI session (the browser owns the history, Q15), so the history before the last user message goes to the model as one rendered block at the start of that message (images and documents kept as blocks); only a pause's state is a stored session. Accepted for the trial (owner, 2026-12-03); wave 7's evaluation shows whether it matters |
| H31 | Claude SDK resume: agent-py works out every answer before the session resumes (an approved tool runs once, in agent-py, in a step of its own; a declined one is the native harness's "declined" text), and the CLI's re-run of the last deferred call returns that result — no `PostToolUse` rewrite, no hook `deny` for a rejection. The fallback resumes the stored session unedited with the answers as a user message, or, with no stored session, starts a fresh one from the browser's history plus the answers |
| H32 | `deep` planning and sub-agents are **always on** (no on/off setting). One in-process `general-purpose` sub-agent with the run's model, route, tools, approvals and system prompt; depth 1 (a sub-agent has no `task` and no `write_todos`); at most 3 `task` calls start per model turn (later ones get an error result); every model call, the sub-agents' included, spends the run's `maxSteps`, which is **20** for a `deep` run whose request sets none (planning and delegation spend model calls; chat's default 6 would end most planned turns). Both numbers are settings: `DEEP_MAX_PARALLEL_SUBAGENTS` (1 to 10) and `DEEP_DEFAULT_MAX_STEPS` (1 to 50); depth stays 1. Configured per graph (`subagents=`), nothing registered process-wide |
| H33 | RUN_EVENTS.md attributes nothing to an inline sub-agent, so its **text and reasoning are not streamed** (they would read as the answer): its tool calls stream in the step of the `task` call, between `handoff` `enter` (subgoal = the task description) and `exit`, and its report is the `task` call's result. Parallel sub-agents run concurrently; an `exit` waits for every sub-agent started after it, so the encoder's "most recent unmatched `enter`" names the right one. A `write_todos` call is shown only as the `plan` event (no tool card; the model still gets its result) |
| H34 | The evaluation's defaults: the models `anthropic/claude-haiku-4.5` and `minimax/minimax-m3.1-flash` (cheap, both offer every agent, both served by the owner's keys), every agent the target serves for them, one run per case. The first comparison's scope and budget are the owner's call |
| H35 | The task set (`harness_eval/tasks.toml`): 12 tasks — plain chat, two reasoning tasks without tools, one web search, a research task that rewards planning, independent sub-questions that reward delegation, `webFetch` gated by approval (approved and denied), an `askUser` turn, a three-turn conversation, a summary of a given text, a strict output format — plus an optional `runCode` task. Only tools an anonymous run gets without extra infrastructure; a task that needs a keyed tool (`webSearch`: `TAVILY_API_KEY`) is skipped where it's missing, and the research / delegation tasks carry start URLs for `webFetch` so they run either way. No automatic grading: each task has a "what a good answer looks like" note |
| H36 | The script is a client of `/v1/runs` (anonymous, interactive; the browser's history and resume rules), not part of the service. Real runs go to an agent-py it starts from the checkout (`--serve`, the developer's `.env`) with the anonymous start limits and the per-IP web-tool window raised, so a public limit never decides a case; nothing in agent-py changes |
| H37 | Tokens come only from the runs' `usage`; what it can't tell is flagged, not shown as 0: `≥` when a run reported none (a pause reports no usage), `n/a` when output came without input (the `deep` agent on a provider reporting input only in `message_start`). Cost only from a price map the owner supplies; the catalog gets no prices |
| H38 | The native agent's id is **`native`** (was `standard`), label **Native**; the other labels name their frameworks: **Deep Agents (LangChain)** (`deep`) and **Claude Agent SDK** (`claude-sdk`), ids unchanged. `standard` is accepted as an alias at every input — a run's `forwardedProps.agent`, `RUNS_AGENTS` (with a startup warning, so a deploy's `.env` needs no edit), the catalog's per-model `agents`, and a stored run's `runs.metadata.agent` on resume (H26) — and stored rows are not rewritten (no migration; readers normalise). New runs record `native`; `GET /v1/models` lists `native` first. The browser reads a `standard` from an older agent-py as `native`, and its store (v42) drops a saved `standard` / `native` (the native agent is never stored). Contract 0.11.0 |

## Waves

| Wave | What | Depends on |
|---|---|---|
| 1 ✅ #320 | `anthropic` 0.105 → 1.17 (H17): `temperature` moves to `extra_body` (1.x dropped the keyword; the wire is unchanged); the real-SDK tests' transport moves to `httpx2` | — |
| 2 ✅ #321 | The `deepseek` provider (H14, H20) and the Minimax clean-up (H21); stream fixes (H28) | — (parallel with 1) |
| 3 ✅ #322 | The agent choice (H26, H27): `forwardedProps.agent` in the contract, `GET /v1/models` lists each model's agents, the Agent dropdown, the refusals (unknown agent, agent not offered for the model, a background run) | — (parallel with 1, 2) |
| 4 ✅ #328 | deepagents adapter: text, tools, approvals / `askUser` with resume from the checkpoint, cancel | 1, 3 |
| 5 ✅ #330 | deepagents planning and sub-agents (H10, H32, H33): `write_todos` → `plan`, an in-process sub-agent → `handoff` enter/exit, its approvals / `askUser` pause and resume inside it, virtual files in run state | 4 |
| 6 ✅ #329 | Claude SDK adapter (the pause/resume spike is done: H18, H23–H25), session store into the checkpoint, the lockdown (no built-in tools, no settings discovery, a per-run temp directory), the session cap (H16) — built: `runs/claude_sdk_harness.py`, contract 0.10.0 (`503 harness_busy`, `checkpoint_too_large`), H30/H31; the `claude-sdk` extra opt-in in the image (H11) | 3 |
| 7 ✅ #331 | The evaluation script (H5, H34–H37): `services/agent-py/harness_eval/`, `bun run eval:harness` (`services/agent-py/README.md` § Harness evaluation). Then the first comparison, on the owner's go | 4 (6 for the full comparison) |
| 8 ✅ #332 | Live text streaming for `deep` and `claude-sdk`, found by wave 7's pilot (Haiku 4.5, plain chat: every chunk of a `deep` / `claude-sdk` answer reached the client at the end, `standard`'s live). Both harnesses emitted live; the anonymous run log's `subscribe` ended at once for a run with no entry yet, so a stream that subscribed before a slower-starting harness's first entry fell back to re-reading the row until the run was over, then sent everything (so the pilot's time to first token for those two agents was the whole run's). `subscribe` now follows such a run (as the Postgres log already did); regression tests on the log, the stream and both harnesses | 7 |
| 9 (branch `harness-w9-native`) | The native agent's id `standard` → `native` and the agents' labels (H38): agent-py (`agent_ids.canonical_agent` at the request, `RUNS_AGENTS`, the catalog and the stored agent a resume runs on), contract 0.11.0, the web app (labels, `standard` from an older agent-py read as `native`, store v42), the evaluation script's defaults, docs; alias tests at each boundary | 8 |

The heavy gates (`test:e2e`, `test:db`, `e2e-live`) share fixed ports and
Docker on one machine, so waves written in parallel run them one at a time.

## Later

- `anthropic` 2.x / API version `2026-10-21` (H17). The evaluation script
  is the live check per provider: run it before and after on each
  provider's models (`--models`).
- Background runs on a trial agent (H3). The script runs interactive,
  anonymous turns only; a signed-in mode (bearer token, Supabase) would
  add background runs and the memory tools.
- Replacing the native harness (H1) — decided on the evaluation's
  results, then daily use (H5).
- Evaluation: repeated runs per case (`--repeat`, medians) once a latency
  difference matters — one run per case is noisy; cases in parallel.
- Chat draws the `plan` event, as its own frontend wave (today it keeps it in the run view only, so a `deep` chat's plan is in the stream and the log but not on screen); inline attribution of a sub-agent's own text (H33).
