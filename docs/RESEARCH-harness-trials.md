# Research: harness trials (Claude Agent SDK, LangChain `deepagents`)

Read 2026-12-01. Scope: whether each candidate can sit behind agent-py's
`HarnessAdapter` seam (`services/agent-py/src/agent_py/runs/harness.py`)
as a trial next to the native harness (`runs/native_harness.py`).
Confidence tags: **H** = stated in a primary source read today; **M** = read
in part, or a primary source implies it; **L** / *inferred* = our reasoning
from the sources, not stated by them. Sources are numbered at the end
as [S1] and so on.

## Verdict

### Claude Agent SDK (`claude-agent-sdk` 0.2.189): poor fit. Trial only as a Claude-only, tool-light spike. Effort **L**

**What fits the seam**
- One `query()` / `ClaudeSDKClient` session per run, consumed as an async
  iterator. `include_partial_messages=True` yields `StreamEvent`s carrying
  the raw Claude API stream events (`text_delta`, `input_json_delta`,
  thinking). These map onto `emitter.token(...)` and the tool steps [S3][S6] (H).
- Our backend tools (webSearch, webFetch, generateImage, searchFiles) and
  wrapped MCP tools can be offered as in-process tools with `@tool` and
  `create_sdk_mcp_server` [S3] (H). External MCP servers can be passed
  as stdio, SSE or HTTP configs [S3] (H).
- Built-ins can be removed from the model's context with `tools` or a bare
  name in `disallowed_tools`. `setting_sources=[]` skips the filesystem
  settings [S3][S9] (H).
- Cancellation: `ClaudeSDKClient.interrupt()` works in streaming mode. The
  turn ends with `terminal_reason` `aborted_streaming` or `aborted_tools` [S3] (H).

**What breaks or needs work**
- **It is a subprocess, not a library.** Each session spawns the bundled
  Claude Code native binary and talks to it over stdio. One session needs
  one subprocess. The suggested starting size is "1 GiB RAM, 5 GiB disk,
  and 1 CPU per agent" [S5] (H). Our planned host is a 4 GB CX22, so it
  could run only a handful of concurrent chats (*inferred*).
- **Interrupts don't fit our pause/resume model.** `can_use_tool` and
  `AskUserQuestion` are awaited in-process: "Execution remains paused until
  your callback returns" [S7] (H). Pausing across processes needs a
  `PreToolUse` hook that returns `defer`. Claude Code honours that only in
  `-p` mode and "only when Claude makes a single tool call in the turn".
  With several calls, `defer` "is ignored with a warning" [S8] (H). Our
  native harness lets the other calls in a step run and then pauses on N
  gated calls at once. The alternatives:
  - keep the subprocess alive across our HTTP resume, which breaks with
    many workers or a restart; or
  - restrict the model to one tool call per turn.

  Both are behaviour changes (*inferred*).
- **Resume state is a transcript, not our opaque checkpoint.** Sessions
  are JSONL files under `~/.claude/projects/<cwd>/` [S4] (H). To resume on
  another host, a `SessionStore` adapter (`append`, `load`, `list_sessions`
  and others) mirrors transcripts to our own backend [S4][S10] (H). Mirror
  writes are best-effort: a failed batch is dropped with a `mirror_error`
  message [S5] (H). To fit the seam we could store the transcript in
  `checkpoint` and write it back to disk before `resume`. That is doable
  but fragile (*inferred*, L).
- **Models.** The SDK speaks Anthropic Messages (`ANTHROPIC_BASE_URL`),
  Bedrock or Vertex/Agent Platform [S11] (H). Anthropic "doesn't support
  routing Claude Code to non-Claude models through any gateway" [S11] (H).
  It also sends the full set of `anthropic-beta` headers and request
  fields by default [S11] (H). Minimax, OpenRouter and Ollama may work
  through their Anthropic-format endpoints, but unsupported and likely to
  break on betas, thinking or effort fields (L, untested).
- **Sub-agents.** Sub-agent tokens are not streamed: `StreamEvent.parent_tool_use_id` "is always `None`" [S3] (H).
  `AskUserQuestion` is not available in sub-agents [S7] (H).
- **Data isolation.** By default the SDK reads `CLAUDE.md`, auto-memory
  and `~/.claude.json`. Isolating each run needs:
  - `setting_sources=[]`;
  - `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`;
  - a `CLAUDE_CONFIG_DIR` and `cwd` for each run;
  - all built-in file and shell tools off.

  This is the hosting guide's own multi-tenant recipe [S5] (H). For
  anonymous runs we must make sure nothing on the container disk is
  reachable (*inferred*).
- **Image size.** The Linux x86_64 wheel is about 178 MB, because it
  bundles the CLI binary [S1] (H). Our slim image grows by that much. The
  binary also needs a matching architecture and libc [S5] (H).

**Main risks:** subprocess memory and concurrency on a small VM; the
single-tool-call `defer` rule; only Claude models are supported; we would
track a fast-moving CLI pinned to the SDK version [S5]; a second
transcript store next to `run_events`.

**Licence and terms:** the package is MIT [S1]. Use is "governed by
Anthropic's Commercial Terms of Service, including when you use it to power
products and services that you make available to your own customers" [S2]
(H). We must use API-key auth: "Anthropic does not allow third party
developers to offer claude.ai login or rate limits for their products"
[S2] (H). Branding rules apply: no "Claude Code" naming [S2] (H).

### LangChain `deepagents` 0.7.44: workable. Best candidate for a real trial. Effort **M**

**What fits the seam**
- It is an in-process Python library on LangGraph. One
  `create_deep_agent(...)` graph can be built per run or cached, and runs
  as a coroutine in our process. There is no subprocess (H, from
  [S12][S13]).
- **Models.** `model` takes a `provider:model` string or a chat-model
  instance [S15] (H). `ChatAnthropic` has `anthropic_api_url` (alias
  `base_url`; env `ANTHROPIC_API_URL`, then `ANTHROPIC_BASE_URL`) and
  `default_headers` [S17] (H). So every route in `config/providers.json`
  (Anthropic, Minimax, AI Gateway, OpenRouter, Ollama, all Anthropic
  Messages) can be served by building a `ChatAnthropic` from
  `model_routes.py`'s target (*inferred*, M).
- **Thinking.** It is supported through `thinking=`, and
  `thinking_delta` is handled in streaming [S17][S18] (H).
- **Human-in-the-loop.**
  - `interrupt_on={tool: True | {"allowed_decisions": [...]}}` takes the
    decisions approve, edit, reject and respond. `respond` is meant for
    `ask_user`-style tools [S14] (H).
  - Parallel gated calls are batched into one interrupt, and you must
    answer "each one in order" [S14] (H). This matches our "N pending
    interrupts, one resume" model.
  - Resume is `Command(resume={"decisions": [...]})` on the same
    `thread_id` [S14] (H).
  - A custom tool can call LangGraph `interrupt()` itself. That covers
    askUser, renderUI and client-side AG-UI tools [S14] (H).
- **Streaming.** `stream_mode="messages"` gives token chunks (with
  `tool_call_chunks`) for the main agent and its sub-agents, keyed by
  namespace. `subgraphs=True` returns `(namespace, data)` [S16] (H).
- **Built-ins can be trimmed.**
  - Planning (`write_todos`) is opt-in since 0.7 [S12] (H).
  - Sub-agents can be turned off: disable the general-purpose sub-agent
    profile and pass no sub-agents, and the `task` tool goes away [S19] (H).
  - `FilesystemMiddleware` can't be removed, but it can be cut to a tool
    allowlist that must include `read_file` [S12][S13] (H).
  - The base prompt can be replaced with a harness profile's
    `base_system_prompt` [S13] (H).
- Licence: MIT [S12-pypi] (H).

**What breaks or needs work**
- **Checkpoint.** HITL requires a checkpointer [S14] (H). There are two
  options:
  - **(a)** Use `langgraph-checkpoint-postgres` 3.2.1 (`AsyncPostgresSaver`,
    psycopg 3, its own tables created by `.setup()`) [S20] (H). The harness
    docstring already allows a checkpointer keyed by run or thread in its
    own tables. Costs: a second Postgres driver next to asyncpg, new tables
    to place under our migrations and RLS rules, and nothing for anonymous
    runs (no DB).
  - **(b)** Use a small custom `BaseCheckpointSaver` that serialises the
    thread's checkpoint into our opaque `checkpoint` dict and rehydrates it
    on resume. This keeps one store and works for anonymous runs
    (*inferred*, L–M: LangGraph's saver interface is pluggable, but we have
    not checked how large the serialised state is).

  We recommend (b) for the trial.
- **Event mapping.** LangChain message chunks have to be translated into
  `RunEmitter` calls (tokens, reasoning, tool input/output, steps, parts).
  The image and file parts from `generateImage` must be re-emitted from
  our tool wrappers. This is moderate work (*inferred*).
- **Mandatory virtual filesystem.** Its tools stay in the prompt even
  when cut down to `read_file`. Use the default `StateBackend`, which is
  thread-scoped state and never touches the disk; never use
  `FilesystemBackend`. This keeps anonymous runs away from host data
  [S12][S13] (M).
- **Cancellation.** The docs don't describe it [S16]. We would cancel the
  asyncio task that drives `astream` when `CancelSignal` fires
  (*inferred*, M).
- **Dependency footprint.** It pulls in:
  - `langchain` ≥1.5.2, `langchain-core` ≥1.8.5, `langgraph` ≥1.2.24
    (1.2.24 is current);
  - `langchain-anthropic` ≥1.7.13, which needs `anthropic` ≥0.120.0;
  - `langchain-google-genai` ≥4.4.3, a hard dependency even unused;
  - `langsmith` ≥0.16.3 and `wcmatch` [S12-pypi][S18-pypi] (H).

  These are pure-Python wheels. The image grows by tens of MB, not
  hundreds (*inferred*, M). `anthropic` ≥0.120 also raises our own pin's
  floor (we declare ≥0.40).
- **AG-UI integration: don't adopt it.** The documented path is the
  TypeScript `@ag-ui/langgraph` adapter in front of a LangSmith Agent
  Server or `langgraph dev` [S21] (H). The Python bridge `ag-ui-langgraph`
  is 0.1.0, uploaded 2026-11-27 [S22] (H). It defaults to an in-memory
  checkpointer [S22] (M). Its resume shape (`{interruptId, status,
  payload}`) is the same AG-UI 1.0 shape as ours [S21] (H), but using it
  would bypass our driver, event log, rejoin cursors and terminal-event
  rules (RUN_EVENTS.md). Map to our internal events instead.
- **Release cadence.** The package releases several times a week
  (0.7.41–0.7.44 between 20 Nov and 1 Dec) [S23] (H). Pin it exactly.

**Main risks:** the checkpoint strategy (Postgres tables vs a serialised
dict); prompt and behaviour drift from the default harness prompt and the
mandatory filesystem tools; the size of the dependency tree and its churn;
fidelity of Anthropic-specific features (cache control, thinking
signatures on resume) through `ChatAnthropic` on non-Anthropic routes
(L, untested).

## Side by side

| | Claude Agent SDK | deepagents |
|---|---|---|
| Runtime and deps | Python ≥3.10. Deps: `anyio`, `jsonschema`, `mcp`<3 (≥1.23), `sniffio`. A native Claude Code binary is bundled in the wheel and runs as one subprocess per session, with no Node needed [S1][S5] (H) | Python ≥3.11, in-process. Deps: LangGraph 1.2, LangChain 1.5, langchain-anthropic, langchain-google-genai, langsmith [S12-pypi] (H) |
| Models we can route | Claude only (supported). Third-party Anthropic-format endpoints are unsupported, and betas are sent [S11] (H) | Any LangChain chat model. `ChatAnthropic(base_url=…)` covers every route we have [S17] (H, routing *inferred*) |
| Tools | `@tool` with in-process MCP. Built-ins removed via `tools` or `disallowed_tools` [S3][S9] (H) | Plain LangChain tools, plus the filesystem tools that can't be removed (they can be cut to an allowlist) [S12][S13] (H) |
| Interrupts and resume | In-process callback. Cross-process `defer` works for a single tool call only and needs a transcript on disk [S7][S8] (H) | LangGraph `interrupt` plus a checkpointer. Batched parallel approvals; `Command(resume=…)` [S14] (H) |
| Streaming | Raw API stream events (`text_delta`, `input_json_delta`, thinking). None from sub-agents [S3][S6] (H) | `messages` mode token chunks, including sub-agents by namespace [S16] (H) |
| Sessions and state | JSONL on local disk; optional `SessionStore` mirror [S4][S10] (H) | Checkpointer: Postgres saver with its own tables, or a custom saver [S20] (H) |
| Sub-agents | `agents=` / `AgentDefinition`. No `AskUserQuestion` inside them [S3][S7] (H) | `task` tool with declarative sub-agents (can be disabled), each with its own `interrupt_on` [S14][S19] (H) |
| Cancellation | `interrupt()` in streaming mode, or kill the subprocess [S3] (H) | Cancel the asyncio task (*inferred*, M) |
| Image impact | About 178 MB wheel (linux x86_64) plus about 1 GiB RAM per live session [S1][S5] (H) | Tens of MB of pure-Python packages (*inferred*, M) |
| Licence | MIT package; Anthropic Commercial Terms; API key only [S1][S2] (H) | MIT [S12-pypi] (H) |

## Parity with the native harness

✅ supported, 🟡 workable with adapter work, ❌ not supported or not realistic.

| Native feature | Claude Agent SDK | deepagents |
|---|---|---|
| Anthropic via `ANTHROPIC_API_KEY` | ✅ | ✅ |
| Minimax, AI Gateway, OpenRouter, Ollama (Anthropic format) | ❌ unsupported by Anthropic; may limp along [S11] | 🟡 `ChatAnthropic(base_url, api_key)` for each route |
| Backend tools (webSearch, webFetch, generateImage, searchFiles) | 🟡 wrap as `@tool`; the SDK's own WebSearch and WebFetch must be disabled | 🟡 wrap as LangChain tools |
| `tool_image` / `tool_file` parts | 🟡 emit from our tool wrapper | 🟡 same |
| `askUser` (choice / input) interrupt across HTTP | 🟡 `defer`, but only for one tool call per turn [S8] | ✅ `interrupt()` in the tool, or `respond` [S14] |
| `renderUI` interrupt | 🟡 as askUser | ✅ as askUser |
| Approval-gated tools (`requireApprovalFor`, MCP-flagged) | 🟡 `defer`, single call only; parallel gated calls ❌ | ✅ `interrupt_on`, batched [S14] |
| Client-side AG-UI tools (client runs it, answers `{value}`) | 🟡 a deferring stub tool | ✅ a stub tool that calls `interrupt()` |
| Cloud and local MCP tools (our `mcp_client.py`, allow-list on resume) | 🟡 wrap ours in-process, or pass servers to the CLI (it then talks to them itself) | 🟡 wrap ours as LangChain tools |
| Attachments (images, documents in user messages) | 🟡 streaming-input messages accept content blocks (M) | 🟡 LangChain content blocks (M) |
| Extended thinking (`reasoningEffort`) and reasoning tokens | ✅ `thinking` / `effort` [S3] | ✅ `ChatAnthropic(thinking=…)`, streamed [S17] |
| Resume from opaque `checkpoint` | 🟡 store the transcript and write it back; `SessionStore` [S10] | 🟡 custom saver into the dict, or Postgres saver tables |
| Rebuild from browser history when there's no checkpoint | 🟡 a fresh session with history as the prompt (lossy) | ✅ pass messages as graph input |
| `apply_answers` (Q63) before the first answer takes effect | 🟡 call it in the hook before returning `allow` | 🟡 call it before `Command(resume)` |
| `maxSteps` | ✅ `max_turns` | ✅ LangGraph `recursion_limit` (M) |
| Cancellation through `CancelSignal` | ✅ `interrupt()` | 🟡 task cancel |
| `ephemeral` (no tools at all) | 🟡 `tools=[]` | 🟡 the filesystem tools can't be removed (allowlist `read_file` at least) |
| Anonymous runs read no user data | 🟡 per-run config dir and cwd, settings off, no built-ins [S5] | ✅ `StateBackend` only |
| Many concurrent runs in one process | ❌ one subprocess and about 1 GiB each [S5] | ✅ coroutines |
| Background `Yielded` (time budget, sub-agent fan-in) | ❌ no step-boundary yield (L) | 🟡 a checkpoint per super-step makes yield and continue possible (L) |

## Recommendation

Trial **deepagents** first, behind `HarnessAdapter`, for interactive runs only:
- a `ChatAnthropic` built from `model_routes`;
- our tools wrapped, with askUser, renderUI and client tools calling `interrupt()`;
- `interrupt_on` from `requireApprovalFor`;
- a custom checkpointer serialised into `HarnessResult.checkpoint`;
- sub-agents and planning off.

Keep the Claude Agent SDK to a throwaway spike, if any. It needs Claude
models only, single-call interrupts and one subprocess per session, and
none of that fits a multi-user chat backend on a small VM.

## Follow-up (owner decisions H7–H12)

The decisions as they were relayed to me:
- trial **both** harnesses;
- add MiniMax and DeepSeek models through their Anthropic-format endpoints;
- each harness saves its pause and resume state into our opaque per-run
  `checkpoint` dict, with no new tables.

Everything below was read 2026-12-01. The confidence tags are as above.

### Claude Agent SDK

**1. State inside our checkpoint.**
- **API.** A `SessionStore` is a `Protocol` with two required methods:
  - `async append(key: SessionKey, entries: list[SessionStoreEntry])`;
  - `async load(key) -> list[SessionStoreEntry] | None`.

  `list_sessions`, `list_session_summaries`, `delete` and `list_subkeys`
  are optional. `SessionKey` is `{project_key, session_id, subpath?}`.
  `project_key` encodes the cwd, and `subpath` holds sub-agent
  transcripts. Entries are "opaque JSON-safe values". `load` must return
  them "deep-equal" and in the same order. You set it with
  `ClaudeAgentOptions.session_store` [S24] (H).
- **Fit.** A per-run store fits our checkpoint (*inferred*, M):
  - `load` returns the entry list taken from `previous_checkpoint`, and
    `None` on a fresh run;
  - `append` collects entries into a list, deduplicated by `entry.uuid`
    as the doc advises;
  - after the run, we put `{"entries": [...], "session_id": ...}` into
    `HarnessResult.checkpoint`.

  An `InMemorySessionStore` ships for tests [S24] (H).
- **The store is a mirror, not the authority.** "The Claude Code
  subprocess always writes each batch … to local disk first", then
  forwards it to `append`. A failed batch is retried up to three times
  in all, then dropped with a `mirror_error` message [S24] (H). The local
  disk is still needed, but it can be temporary:
  - **On a resume from the store**, the SDK writes the loaded transcript
    into a temporary config directory, runs the CLI with
    `CLAUDE_CONFIG_DIR` pointing there, and deletes the directory when
    the run ends [S24] (H).
  - **On a fresh run**, set `CLAUDE_CONFIG_DIR` to a private temp
    directory in `env` and delete it afterwards [S24] (H).
  - `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` skips transcript writes entirely
    [S4][S28] (H). That would starve the mirror, so it is not for runs
    that must be resumable (*inferred*).
- **Consequence.** A dropped `mirror_error` batch means a corrupt
  checkpoint. The adapter must fail the run, or refuse to return
  `Interrupted`, whenever it sees one (*inferred*).
- **Size.**
  - Not documented.
  - As a proxy, I measured 126 local Claude Code CLI transcripts on this
    machine: median 417 KB, p10 5 KB, p90 25 MB. These are long coding
    sessions.
  - A 4-turn transcript was 275 KB, of which only 55 KB was message
    content. The rest was per-entry metadata such as `api-request` blobs,
    cost state and attachments.
  - Expect chat checkpoints of 100 KB to a few MB in `runs.checkpoint`,
    plus base64 attachments (M, measured on the interactive CLI, not the
    SDK).
- **Starting from a supplied history instead of files: not documented.**
  - `resume` takes a session ID.
  - `resume_session_at` truncates a stored session at a message UUID.
  - Streaming input sends new *user* messages [S3][S29] (H).
  - Synthesising transcript entries ourselves would mean writing the
    SDK's undocumented, SDK-owned format (L). The documented fallback
    starts a fresh session with the prior context folded into the prompt
    [S4] (H). That loses detail.

**2. Pausing across HTTP requests.**
- **(a) Deny or interrupt, then inject results.**
  - `PermissionResultDeny(message, interrupt=True)` aborts the turn, with
    `terminal_reason` `aborted_tools` [S3] (H).
  - Injecting a `tool_result` for a `tool_use` the SDK didn't execute is
    **not documented**. The only inputs are user messages, and the denied
    call already has an error result in the transcript (L).
  - The workable variant: deny with a message such as "awaiting the
    user", end the run, then on resume send the answers as a user text
    message. The model sees "denied" followed by the answer. It works but
    is lossy, and it doesn't match our native resume (*inferred*, M).
  - With parallel calls, the behaviour of the sibling calls after an
    interrupting deny is undocumented (L).
- **(b) `defer`.**
  - A `PreToolUse` hook returns `permissionDecision: "defer"`. The result
    carries `stop_reason: "tool_deferred"` and
    `deferred_tool_use {id, name, input}`. You then resume the session,
    `PreToolUse` fires again, and the hook returns `allow` with the
    answer in `updatedInput` [S8] (H). `ResultMessage.deferred_tool_use`
    exists in the Python SDK [S3] (H).
  - Constraints, all (H) [S8]:
    - honoured only in non-interactive (`-p`) mode, which is what SDK
      apps use;
    - "only when Claude makes a single tool call in the turn". With
      "several tool calls at once" it "is ignored with a warning and the
      tool proceeds through the normal permission flow";
    - `updatedInput` and `additionalContext` are ignored on `defer`;
    - no timeout;
    - the resume must not send a prompt, or Claude answers it without
      the tool result;
    - if the tool is gone on resume, the stop reason is
      `tool_deferred_unavailable`.
  - **Parallel gated calls break it.** Unless the model is held to one
    tool call per turn, a second gated call falls through to
    `can_use_tool` in-process (*inferred* from [S8]).
  - Approvals for MCP tools fit naturally. askUser and renderUI need our
    own tools, because `AskUserQuestion` in `-p` needs a permission host
    [S8] (H).
- **(c) Gated tools as our own in-process MCP tools that end the session.**
  - The tool returns a placeholder result and records the pending
    interrupt. Then we stop before the next model call.
  - `PostToolBatch` with `continue: false` "stops the agentic loop before
    the next model call" and sees the whole batch [S8] (H). That is the
    right hook, but the SDK hooks table marks `PostToolBatch` as
    **TypeScript-only** [S25] (H).
  - In Python, `PostToolUse` with `continue_=False` does exist. It fires
    once per tool and concurrently for parallel calls [S8][S25] (H).
    Whether the other calls in the batch finish first is undocumented
    (L).
  - On resume, the placeholder is already the tool result, so the real
    answer must arrive as a user message. That has the same loss as (a).
- **Verdict.** For one gated call, (b) is the only documented exact
  round trip. For several parallel gated calls, nothing in the Python SDK
  reproduces our model exactly. The trial should either take (a) or (c)
  with "answer as user message" semantics, or disable parallel tool use.
  The SDK documents no `disable_parallel_tool_use` option; that is a gap
  to test. DeepSeek ignores the field anyway [S27].

**3. Non-Claude models in practice.**
- **DeepSeek documents Claude Code use** [S26] (H). Its setup:
  - `ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic`;
  - `ANTHROPIC_AUTH_TOKEN=<key>`;
  - `ANTHROPIC_MODEL=deepseek-flash[1m]`, with the
    `ANTHROPIC_DEFAULT_{OPUS,SONNET}_MODEL` variables set the same;
  - `ANTHROPIC_DEFAULT_HAIKU_MODEL=deepseek-flash` and
    `CLAUDE_CODE_SUBAGENT_MODEL=deepseek-flash`;
  - `CLAUDE_CODE_EFFORT_LEVEL=max` and
    `CLAUDE_CODE_AUTO_COMPACT_WINDOW=786432`.
- **MiniMax documents Claude Code use** [S30] (H). Its setup:
  - `ANTHROPIC_BASE_URL=https://api.minimax.io/anthropic` and
    `ANTHROPIC_AUTH_TOKEN`;
  - `ANTHROPIC_MODEL` and every `ANTHROPIC_DEFAULT_*_MODEL` set to
    `MiniMax-M3.1-Flash[1m]`;
  - `CLAUDE_CODE_AUTO_COMPACT_WINDOW=524288` and
    `CLAUDE_CODE_EFFORT_LEVEL=max`.
- **What the vendors say about the Agent SDK.** Neither vendor mentions
  it, only the CLI. Since the SDK drives the same CLI, the same `env`
  values should apply per session through `ClaudeAgentOptions.env`, which
  is merged over the process environment [S3] (*inferred*, M).
- **The `[1m]` suffix** is a Claude Code model-alias convention, not an
  API model id (*inferred*, M).
- **Name mapping and gaps.**
  - `ANTHROPIC_MODEL` is the main model. `ANTHROPIC_DEFAULT_HAIKU_MODEL`
    covers the haiku alias and background tasks.
    `ANTHROPIC_SMALL_FAST_MODEL` is deprecated [S28] (H).
  - For a model ID it doesn't recognise, Claude Code assumes a 1M-token
    context window and the full set of Claude API fields
    [S11-protocol] (H).
  - `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` strips pre-release
    `anthropic-beta` headers and the fields paired with them, for
    gateways that reject them [S28] (H).
  - Anthropic still "doesn't support routing Claude Code to non-Claude
    models" [S11] (H). Support therefore comes from the vendors, not
    Anthropic.
- **Known endpoint gaps** are listed in item 6 below. Thinking blocks
  must be passed back unchanged; DeepSeek and MiniMax both say so (H).
  Claude Code keeps them in its transcript (M).

**4. Resource facts.**
- **Memory.** "1 GiB RAM, 5 GiB disk, and 1 CPU per agent is a
  reasonable starting point". This is documented as a floor, not a
  measurement, and memory grows with session length [S5] (H).
- **Startup latency.** No figure is documented. TypeScript has
  `startup()` and `prewarm()` to pre-spawn the CLI. Python has no
  `startup()` equivalent [S24][S31] (H).
- **One process per session.** "One agent session maps to one
  subprocess. Running N concurrent sessions takes N subprocesses" [S5]
  (H). One CLI process can't serve several concurrent sessions.
- **Capping concurrency** is up to us, for example with an
  `asyncio.Semaphore` around `query()` sized by "(host RAM − overhead) /
  per-session RAM ceiling" [S5] (H for the formula, *inferred* for the
  semaphore).

**5. Locking it down for hosted multi-user runs.**
- **Settings off.** `setting_sources=[]` drops user, project and local
  settings, CLAUDE.md, skills, agents and commands. It is only honoured
  from Python SDK 0.1.60 [S3][S32] (H).
- **Read regardless of `setting_sources`** [S32] (H):
  - managed policy;
  - `~/.claude.json`, which can be moved with `CLAUDE_CONFIG_DIR`;
  - auto-memory, which `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` turns off;
  - claude.ai connectors, which `strict_mcp_config=True` turns off.
- **Built-in tools.** The CLI's `--tools ""` disables all of them, but
  doesn't affect MCP tools [S33] (H). The Python SDK's
  `tools: list[str]` maps to it; passing `tools=[]` is (M) and needs
  testing. A bare name in `disallowed_tools` removes that tool from
  context [S9] (H).
- **Skills and plugins.** Pass `skills=[]` and leave `plugins` empty
  [S3] (H).
- **Network traffic.** `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` stops
  auto-update, telemetry and feature-flag traffic [S28] (H).
- **Per run.** Give each run its own temp `cwd` and `CLAUDE_CONFIG_DIR`,
  deleted after the run [S5][S24] (H).
- **Still needs a test.** The CLI's own cache, temp and log paths
  outside `CLAUDE_CONFIG_DIR` are not enumerated in what I read. Running
  the container non-root with only the temp directory writable is the
  safe default (*inferred*).

### Endpoints (any harness)

**6. DeepSeek Anthropic API** [S27] (H unless marked).
- **URL and auth.** Base URL `https://api.deepseek.com/anthropic`. Auth
  is `x-api-key` or `Authorization: Bearer`.
- **Models.** `deepseek-flash` and `deepseek-v4-pro`. A `claude-opus*`
  name maps to `deepseek-v4-pro`, any other `claude*` name maps to
  `deepseek-flash`, and any other unknown name gets a 400.
- **Header and request fields.**
  - `anthropic-beta` and `anthropic-version` are ignored.
  - `thinking` is enabled or disabled, and `adaptive` is treated as
    enabled.
  - `budget_tokens`, `top_k`, `mcp_servers` and `container` are ignored.
    `output_config` supports only `effort`. `temperature` is fixed at 1.0
    in thinking mode.
- **Tools.**
  - `tools` support `name`, `description` and `input_schema`.
  - `cache_control` and `disable_parallel_tool_use` are ignored.
    `type:"custom"` returns 422.
  - In thinking mode, `tool_choice` `any` with only client tools, and
    `tool` (a named tool), both return 400.
  - After a client `tool_use`, the next user message must carry a
    `tool_result` for **every** call, placed **before any text**.
  - Thinking blocks must be passed back when tool calls continue,
    otherwise a 400 is possible.
- **Content.**
  - Images work only on `deepseek-flash`, in user and tool_result
    content. They are a 400 in assistant messages, and `deepseek-v4-pro`
    replaces them with "[Unsupported Image]".
  - Documents work with `file` and `text` sources only.
  - `redacted_thinking`, `search_result` and `mcp_tool_*` blocks are
    unsupported.
- **Streaming.** Server-sent events (SSE) from `message_start` to
  `message_stop`. Usage arrives only in the final `message_delta`.
  A connection closed before `message_stop` means an incomplete response.
- **For our native harness:**
  - A direct `deepseek` provider would be new:
    `{"type": "anthropic", "baseURL": "https://api.deepseek.com/anthropic",
    "apiKeyEnv": "DEEPSEEK_API_KEY"}`, with `upstreamId: "deepseek-flash"`
    on `deepseek/deepseek-v4-flash`. Today that model routes only via
    the gateway.
  - Treat a missing `message_stop` as a failure.
  - Keep thinking blocks in the resume `turn`. Our checkpoint already
    stores the raw Anthropic turn.
  - Gate `supportsVision` per model.
  - Note that `cache_control` is a no-op there (*inferred*).

**7. MiniMax Anthropic API** [S34][S35] (H unless marked).
- **URLs.**
  - International: `https://api.minimax.io/anthropic`.
  - China: the CN docs, which now live on `platform.minimax.cn`
    (`platform.minimaxi.com` redirects there), give
    `https://api.minimax.cn/anthropic`.
  - `api.minimaxi.com`, `api.minimax.cn`, `api.minimax.io`, and the
    `api.minimax.chat` named in our `.env.example`, all answered an
    unauthenticated POST with 401. So they are live, but only `.io` and
    `.cn` are what the docs show today (M).
- **Auth.** `Authorization: Bearer`, or `ANTHROPIC_API_KEY` with the SDK.
- **Models.** "Currently only supports" `MiniMax-M3.1-Flash` and
  `MiniMax-M3`. Our catalog still routes `minimax/minimax-m2.7` via
  `minimax-cn` (upstream `minimax-m2.7`), which is worth re-checking.
- **Thinking.**
  - M3.1-Flash always thinks: `thinking: disabled` returns a 400.
    `output_config.effort` takes `low` through `max`, defaults to `max`,
    and `none` returns a 400.
  - M3 doesn't think by default; `adaptive` turns it on.
  - Thinking blocks must be returned unchanged.
- **Tools and other fields.** `tool_choice` accepts only `auto`.
  `temperature`, `top_p`, `top_k`, `stop_sequences`, `mcp_servers`,
  `context_management` and `container` are ignored.
- **Content.** Image and video input work. `count_tokens` is supported.
- **Implications for us.**
  - MiniMax-M3.1-Flash conflicts with `ephemeral` and no-reasoning calls
    that send `thinking: disabled`.
  - Forced tool calls (`tool_choice` other than `auto`) won't work. Our
    structured calls should keep running on the default model.
    `supportsStructuredOutput` stays false (*inferred*).

**8. deepagents with these endpoints via `ChatAnthropic(base_url=…)`.**
- **No issue specific to MiniMax or DeepSeek.** A search of
  langchain-ai/deepagents and langchain-ai/langchain on 2026-12-01 found
  none. The deepagents MiniMax provider work uses MiniMax's
  OpenAI-compatible endpoint, not `ChatAnthropic` [S36] (H).
- **Open `langchain-anthropic` issues that bite exactly these endpoints**
  [S37] (H that they're open; *inferred* that they apply):
  - #41802: mixed user and tool messages can put text *before*
    `tool_result`. DeepSeek requires the opposite order.
  - #42045: streamed usage is wrong, and the stream can complete
    "successfully" without `message_stop`. DeepSeek puts usage only in
    the last `message_delta` and treats a missing `message_stop` as
    incomplete.
  - #41811: OpenAI built-in tool blocks from earlier turns are sent on
    to the Messages API. This matters only with mixed providers.
- **Claude-only defaults to switch off on these routes** (*inferred*,
  M):
  - prompt-caching middleware, which DeepSeek ignores;
  - the proposed `drop_stale_thinking` beta, PR #41953 (open);
  - any `tool_choice` other than `auto` on MiniMax.
- **Checkpoint into the dict.** LangGraph's `InMemorySaver` keeps
  `storage`, `writes` and `blobs` dicts. It serialises through
  `JsonPlusSerializer.dumps_typed`, which yields `(type, bytes)`, and that
  can be base64-encoded into our JSON [S38] (H for the structure). So a
  per-run saver can be exported into `HarnessResult.checkpoint` and
  rebuilt from `previous_checkpoint` with no tables (*inferred*, M). Pin
  `allowed_msgpack_modules` when loading [S38] (H that the option
  exists).

**Net effect on the verdict.**
- deepagents stays the cleaner trial. Both endpoints are reachable
  through `ChatAnthropic`, given workarounds for #41802 and #42045 and
  no forced `tool_choice` on MiniMax.
- The Claude Agent SDK trial is feasible with the per-run dict
  `SessionStore` and temporary config directories. Its interrupt fidelity
  is exact only for one gated call per turn. Plan the trial around
  "answers as a user message", or prove that parallel tool calls can be
  turned off.

## Sources (all read 2026-12-01)

- [S1] PyPI `claude-agent-sdk` (0.2.189, files uploaded 2026-11-25, MIT, deps): https://pypi.org/pypi/claude-agent-sdk/json
- [S2] Agent SDK overview (terms, auth, branding): https://code.claude.com/docs/en/agent-sdk/overview
- [S3] Agent SDK Python reference (`ClaudeAgentOptions`, `@tool`, `interrupt()`, `StreamEvent`, permission results): https://code.claude.com/docs/en/agent-sdk/python
- [S4] Agent SDK sessions (disk location, resume, across hosts): https://code.claude.com/docs/en/agent-sdk/sessions
- [S5] Hosting the Agent SDK (subprocess model, resources, multi-tenant isolation, SessionStore notes): https://code.claude.com/docs/en/agent-sdk/hosting
- [S6] Agent SDK streaming output: https://code.claude.com/docs/en/agent-sdk/streaming-output
- [S7] Agent SDK approvals and user input: https://code.claude.com/docs/en/agent-sdk/user-input
- [S8] Claude Code hooks, "Defer a tool call for later": https://code.claude.com/docs/en/hooks (also the Agent SDK hooks page https://code.claude.com/docs/en/agent-sdk/hooks)
- [S9] Agent SDK custom tools (tool access, `always_ask`): https://code.claude.com/docs/en/agent-sdk/custom-tools
- [S10] Agent SDK session storage (`SessionStore` protocol): https://code.claude.com/docs/en/agent-sdk/session-storage
- [S11] LLM gateways and the gateway protocol (formats, non-Claude models): https://code.claude.com/docs/en/llm-gateway, https://code.claude.com/docs/en/llm-gateway-protocol
- [S12] Deep Agents overview: https://docs.langchain.com/oss/python/deepagents/overview. [S12-pypi] PyPI `deepagents` (0.7.44, uploaded 2026-12-01, MIT, deps): https://pypi.org/pypi/deepagents/json
- [S13] Deep Agents customization: https://docs.langchain.com/oss/python/deepagents/customization
- [S14] Deep Agents human-in-the-loop: https://docs.langchain.com/oss/python/deepagents/human-in-the-loop
- [S15] Deep Agents models: https://docs.langchain.com/oss/python/deepagents/models
- [S16] Deep Agents streaming: https://docs.langchain.com/oss/python/deepagents/streaming
- [S17] `langchain_anthropic/chat_models.py` (`anthropic_api_url` alias `base_url`, env fallbacks, `thinking_delta`): https://github.com/langchain-ai/langchain/blob/master/libs/partners/anthropic/langchain_anthropic/chat_models.py
- [S18] LangChain Anthropic integration (extended thinking): https://docs.langchain.com/oss/python/integrations/chat/anthropic. [S18-pypi] PyPI `langchain-anthropic` 1.7.13: https://pypi.org/pypi/langchain-anthropic/json
- [S19] Deep Agents sub-agents (running without sub-agents): https://docs.langchain.com/oss/python/deepagents/subagents
- [S20] PyPI `langgraph-checkpoint-postgres` 3.2.1: https://pypi.org/pypi/langgraph-checkpoint-postgres/json (and `langgraph` 1.2.24, MIT: https://pypi.org/pypi/langgraph/json)
- [S21] Deep Agents AG-UI: https://docs.langchain.com/oss/python/deepagents/ag-ui
- [S22] PyPI `ag-ui-langgraph` 0.1.0: https://pypi.org/pypi/ag-ui-langgraph/json
- [S23] deepagents GitHub releases: https://github.com/langchain-ai/deepagents/releases
- [S24] Agent SDK session storage (the `SessionStore` protocol, dual-write, resume from the store, mirror retries): https://code.claude.com/docs/en/agent-sdk/session-storage
- [S25] Agent SDK hooks (the Python and TypeScript availability table): https://code.claude.com/docs/en/agent-sdk/hooks
- [S26] DeepSeek, Integrate with Claude Code: https://api-docs.deepseek.com/quick_start/agent_integrations/claude_code
- [S27] DeepSeek, Using the Anthropic API: https://api-docs.deepseek.com/guides/anthropic_api
- [S28] Claude Code environment variables: https://code.claude.com/docs/en/env-vars
- [S29] Agent SDK streaming input: https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode
- [S30] MiniMax, Claude Code (Token Plan): https://platform.minimax.io/docs/token-plan/claude-code
- [S31] Agent SDK TypeScript reference (`startup()`, `prewarm()`): https://code.claude.com/docs/en/agent-sdk/typescript
- [S32] Agent SDK Claude Code features ("What settingSources does not control"): https://code.claude.com/docs/en/agent-sdk/claude-code-features
- [S33] Claude Code CLI reference (`--tools`, `--bare`, `--no-session-persistence`): https://code.claude.com/docs/en/cli-reference
- [S34] MiniMax Anthropic API (international): https://platform.minimax.io/docs/api-reference/text-anthropic-api
- [S35] MiniMax Anthropic API (China, `api.minimax.cn`): https://platform.minimax.cn/docs/api-reference/text-anthropic-api
- [S36] deepagents PR #5182 (MiniMax provider, OpenAI-compatible): https://github.com/langchain-ai/deepagents/pull/5182
- [S37] langchain issues #41802, #42045, #41811 and PR #41953: https://github.com/langchain-ai/langchain/issues/41802, https://github.com/langchain-ai/langchain/issues/42045, https://github.com/langchain-ai/langchain/issues/41811, https://github.com/langchain-ai/langchain/pull/41953
- [S38] LangGraph `InMemorySaver` and `JsonPlusSerializer` source: https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/checkpoint/memory/__init__.py, https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/checkpoint/serde/jsonplus.py
