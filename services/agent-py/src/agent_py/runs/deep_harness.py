"""The `deep` agent — LangChain deepagents behind `HarnessAdapter`.

Harness trials waves 4 and 5 (`docs/PLAN-harness-trials.md`,
H3/H4/H9/H10/H19/H32): a second harness for interactive runs. This module imports LangChain, so
nothing imports it unless `RUNS_AGENTS` enables `deep` and the `deep`
extra is installed (`runs/agents.py` imports it lazily, H11).

**What runs.** One `create_deep_agent` graph per run, on a `ChatAnthropic`
built for the run's model from `model_routes.py`'s target: the provider's
own SDK client (base URL, credential, headers), so every configured route
works; OpenRouter's backup models ride in `extra_body` as on the native
path. No forced `tool_choice`; Anthropic's prompt-caching middleware only
on the direct `anthropic` route (it is swapped for a no-op elsewhere).
Thinking follows the run's `reasoningEffort` as on the native harness
(`reasoning_effort.thinking_params`), off on a resume whose paused turn
did not think. The filesystem middleware is cut to `read_file` (its
minimum: it reads back large tool results the harness moved into the
run's virtual files) on the `StateBackend` — run state, so the
checkpoint, never disk: every backend the graph gets is one. The system
prompt is the native harness's (`harness_hooks` prompt sections);
deepagents adds no base prompt, `TodoListMiddleware` its planning
guidance.

**Planning and sub-agents (wave 5, H10, H32)** — always on.
`TodoListMiddleware` offers `write_todos`; each call becomes a `plan`
event with the whole list (`_plan_items`: ids are the positions, the
statuses map one to one), and no `tool_input` / `tool_output` — the tool
still runs, so the model gets its result and the state its `todos`.
The `task` tool runs one sub-agent type, `general-purpose`, passed by
that name in `subagents=` (so deepagents adds no default one; nothing is
registered process-wide): the run's `ChatAnthropic`, the same tools, our
prompt plus `_SUBAGENT_FRAMING`, and its own `_Bridge` on the run's
`_Turn` — so its calls run, gate, taint and stream exactly as the main
agent's, and its model calls spend the same `max_steps` budget. It has
no `write_todos` (its plan would replace the run's) and no `task`
(depth 1). A `task` call is `tool_input`, `handoff` `enter` (subgoal =
the description), the sub-agent's `tool_input` / `tool_output`s,
`handoff` `exit`, then the call's `tool_output` (the sub-agent's report)
— all in the step of the model call that made it: a sub-agent's model
calls open no step, and its tokens (text, reasoning) are not streamed,
because RUN_EVENTS.md has no inline attribution (an inline sub-agent's
events would read as the parent's answer). Parallel `task` calls run
concurrently; an inline `exit` closes the most recent open `enter` of
its agent, so one that ends first waits for those started after it
(`_exit_handoffs`). At most `MAX_PARALLEL_SUBAGENTS` start per model
turn (`DEEP_MAX_PARALLEL_SUBAGENTS`, default 3); later ones get an
error result. A run whose request sets no `maxSteps` gets
`DEEP_DEFAULT_MAX_STEPS` model calls (default 20; planning and
sub-agents spend them too). Both are settings (H32).

**Tools (H4).** The native harness's toolset — the hooks' tool
contributors: skills (`webSearch`, `webFetch`, `generateImage`,
`searchFiles`, `runCode`), cloud and local MCP tools, memory tools —
plus `askUser` / `renderUI` and the client's AG-UI tools, each offered as
a LangChain tool carrying the descriptor's JSON schema. They never run
through LangChain: the bridge middleware (`_Bridge.awrap_tool_call`) runs
every call with `chat_loop.execute_tool`, as the native loop does, and
hands the `ToolRun` to the event stream, so `tool_output` and the
`tool_image` / `tool_file` / `code_result` / `mcp_app` parts are the
native ones. deepagents' own `read_file` runs through its handler.
`ephemeral` runs and models the catalog marks `supportsTools: false` are
offered no tool at all (not even `read_file`).

**Events.** The graph is driven with `astream(stream_mode=["messages",
"custom"], subgraphs=True)` in a task of its own; this coroutine is the
only one that calls the emitter, in stream order: the bridges write
`model_start` / `model_end` / `tool_run` / `plan` / `handoff` custom
events, the main graph's `model` node's message chunks are the tokens
(text, and reasoning from thinking blocks). So a
step is `step_start`, tokens, a `tool_input` per call, then each call's
`tool_output` (+ parts), `step_end` — the native shape (RUN_EVENTS.md).

**Interrupts and resume (H9).** A gated call — `askUser`, `renderUI`, a
client tool, `requireApprovalFor`, an MCP server's approval — calls
LangGraph `interrupt()` in the bridge before anything runs. Parallel
calls are one super-step: the step's other calls still run (their writes
are kept), and every gated call pauses, so the run ends `Interrupted`
with one `PendingInterrupt` per gated call (id = the tool call id), as
the native harness does — a sub-agent's included: its `interrupt()`
bubbles out of the `task` call (the parent's other calls still run), and
a resume re-enters the `task` call, whose sub-agent continues from its
own checkpoint (LangGraph's subgraph namespace in the same thread). The
sub-agent's `enter` is emitted again by the resume; the paused run's
stays open and the stream's close ends it (RUN_EVENTS.md § 6.4). The state goes into the run's opaque
`checkpoint`, no tables (research option (b)):

    {"harness": "deep-v1", "version": 1,
     "graph": {"thread", "storage", "writes", "blobs"},  # the LangGraph thread
     "pending": [{"toolCallId", "toolName", "args", "client"}],
     "taintedBy": "<first untrusted tool>" | null,
     "allowedMcpServerIds": ["<server id>"] | null}

`graph` is the per-run `InMemorySaver`'s whole thread — every namespace
(a sub-agent's state is a subgraph namespace of it), and every
checkpoint: deepagents keeps `messages` in a `DeltaChannel`, rebuilt by
replaying ancestor writes, so one checkpoint alone is not the state —
with every serialised value base64'd. A resume rebuilds the saver from it (msgpack loading pinned to
LangGraph's safe types: messages, `Send`, `Interrupt`, …), records that
it applies the answers (`RunInput.apply_answers`, Q63), and continues
with `Command(resume={interrupt id: answer})`: an approved call runs, a
declined one tells the model so, an answer becomes the result
(`native_harness.answer_call`). The browser's history is not re-read on
a resume — the thread is the state. Without a usable checkpoint (none
stored, an anonymous run's expired, another harness's) the resume fails
`invalid_state`: unlike the native harness this one does not rebuild a
turn from the browser's history (H29). State over `RUNS_CHECKPOINT_MAX_BYTES`
(H19) fails the run `checkpoint_too_large` instead of pausing.

**Cancel.** The task driving `astream` is cancelled the moment the
cancel signal fires (the model stream or tool in flight is abandoned,
a sub-agent's too);
the emitter is never interrupted mid-append. An open step is closed, and
the run returns `Cancelled`.

**Limits.** `maxSteps` caps model calls (`max_steps`), the sub-agents'
included; `DEEP_DEFAULT_MAX_STEPS` when the request sets none.
Background runs are refused (`unsupported`; the registry already answers
them `400 agent_interactive_only`, H3). Token usage is what
langchain-anthropic reports — the `message_delta` usage only, so input
tokens are 0 on a provider that sends them only in `message_start`
(langchain-anthropic #42045; wave 7 should read usage with that in mind).
A model stream that ends without a stop reason fails the run (H28).
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, cast

import structlog
from deepagents import FilesystemMiddleware, FsToolName, SubAgent, create_deep_agent
from deepagents.backends import StateBackend
from langchain.agents.middleware import AgentMiddleware, TodoListMiddleware
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.config import get_stream_writer
from langgraph.errors import GraphRecursionError
from langgraph.types import Command, interrupt

from ..chat import generate_suggestions
from ..chat_loop import (
    TRUSTED_TOOLS,
    CancelRequested,
    LoopResult,
    LoopSucceeded,
    PendingCall,
    ToolRun,
    UsageMeter,
    categorize_provider_error,
    emit_tool_run,
    execute_tool,
    race_cancel,
)
from ..emitter import RunEmitter
from ..events import PlanEvent, PlanItem, PlanItemStatus, SuggestionsEvent
from ..model_allowlist import UnknownModelError, get_model_allowlist
from ..model_routes import ANTHROPIC_DIRECT, ModelTarget, client_for
from ..providers.anthropic_provider import AsyncAnthropicClient, IncompleteStreamError
from ..rate_limit import ToolBudgets
from ..reasoning_effort import thinking_params
from ..settings import Settings
from ..tools import RunToolContext, ToolDescriptor
from .harness import CancelSignal, HarnessResult, ResumeAnswer, RunInput
from .harness_hooks import DEFAULT_HOOKS, HITL_TOOLS
from .history import last_user_text, normalize, to_anthropic
from .hook_types import (
    TURN_CONTENT_KEY,
    HarnessHooks,
    Toolset,
    add_turn_content,
    build_system_prompt,
    build_toolset,
    seed_taint,
)
from .model import Cancelled, Failed, Interrupted, Succeeded
from .native_harness import (
    APPLY_FAILED_MESSAGE,
    BudgetPolicy,
    PoolProvider,
    ToolsetBuilder,
    _client_tools,
    _default_pool,
    _hook_context,
    _pending_interrupt,
    answer_call,
)
from .options import parse_run_options

logger = structlog.get_logger(__name__)

__all__ = [
    "CHECKPOINT_VERSION",
    "HARNESS_NAME",
    "ClientFactory",
    "DeepHarness",
    "RunSaver",
    "build_deep_harness",
    "stub_client_factory",
]

HARNESS_NAME = "deep-v1"
CHECKPOINT_VERSION = 1
DEFAULT_MAX_TOKENS = 4096
#: The graph's one thread (each run has its own saver).
_THREAD = "deep"
#: deepagents' own tools the filesystem middleware offers (read-only on
#: the run's virtual files: they never taint a turn).
_FS_TOOLS: tuple[FsToolName, ...] = ("read_file",)
_UNUSED_KEY = "unused-the-async-client-carries-the-credential"
#: deepagents' planning tool (`TodoListMiddleware`): shown as the `plan`
#: event, never as a tool call.
PLAN_TOOL = "write_todos"
#: deepagents' sub-agent tool (`SubAgentMiddleware`).
TASK_TOOL = "task"
#: The one sub-agent type (H32).
SUBAGENT_NAME = "general-purpose"
#: `task` calls one model turn may make; later ones are refused (H32).
#: The default of `DEEP_MAX_PARALLEL_SUBAGENTS`.
MAX_PARALLEL_SUBAGENTS = 3
#: The model-call budget of a `deep` run whose request sets no `maxSteps`:
#: planning and sub-agents spend model calls too (H32). The default of the
#: `DEEP_DEFAULT_MAX_STEPS` setting.
DEEP_DEFAULT_MAX_STEPS = 20
_SUBAGENT_DESCRIPTION = (
    "A general-purpose sub-agent with the same tools as you, for a self-contained "
    "part of the work (research, a multi-step lookup). It sees only the description "
    "you give it and returns one final report."
)
_SUBAGENT_FRAMING = (
    "You are a sub-agent: another agent gave you the task in the user message. "
    "Do it with your tools, then answer with one complete final report. The calling "
    "agent sees only that last message, not your intermediate work."
)


def _too_many_subagents(cap: int) -> str:
    return (
        f"Not started: at most {cap} {'sub-agent' if cap == 1 else 'sub-agents'} run at once. "
        "Wait for these results, then start the rest."
    )


_PLAN_STATUSES: frozenset[str] = frozenset(("pending", "in_progress", "completed"))

ClientFactory = Callable[[ModelTarget | None], AsyncAnthropicClient | None]
"""A model target → the raw SDK client serving it (None → the default
model's). Tests pass one over an `httpx2.MockTransport`."""


# --- The checkpoint saver ----------------------------------------------------------------


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def _strict_serde() -> JsonPlusSerializer:
    """Msgpack loading pinned to LangGraph's `SAFE_MSGPACK_TYPES` (messages,
    `Send`, `Interrupt`, …): any other type in a stored state is blocked,
    never imported."""
    return JsonPlusSerializer(allowed_msgpack_modules=None)


class RunSaver(InMemorySaver):
    """A per-run `InMemorySaver` whose one thread is exported into the
    run's `checkpoint` dict and rebuilt from it (H9). The stored values
    are already serialised (`serde.dumps_typed` → `(type, bytes)`); the
    export base64s the bytes."""

    def __init__(self) -> None:
        super().__init__(serde=_strict_serde())

    def export_thread(self, thread_id: str) -> dict[str, object]:
        storage = [
            [ns, cid, ck[0], _b64(ck[1]), md[0], _b64(md[1]), parent]
            for ns, checkpoints in self.storage.get(thread_id, {}).items()
            for cid, (ck, md, parent) in checkpoints.items()
        ]
        writes = [
            [ns, cid, task_id, idx, channel, value[0], _b64(value[1]), path]
            for (thread, ns, cid), entries in self.writes.items()
            if thread == thread_id
            for (task_id, idx), (_task, channel, value, path) in entries.items()
        ]
        blobs = [
            [ns, channel, version, value[0], _b64(value[1])]
            for (thread, ns, channel, version), value in self.blobs.items()
            if thread == thread_id
        ]
        return {"thread": thread_id, "storage": storage, "writes": writes, "blobs": blobs}

    @classmethod
    def restore(cls, raw: object) -> tuple[RunSaver, str] | None:
        """A saver holding the exported thread, and its id; None when `raw`
        is not a well-formed export."""
        try:
            if not isinstance(raw, Mapping):
                return None
            thread = raw["thread"]
            if not isinstance(thread, str):
                return None
            saver = cls()
            for ns, cid, ck_t, ck_b, md_t, md_b, parent in raw["storage"]:
                saver.storage[thread][ns][cid] = (
                    (ck_t, _unb64(ck_b)),
                    (md_t, _unb64(md_b)),
                    parent,
                )
            for ns, cid, task_id, idx, channel, v_t, v_b, path in raw["writes"]:
                saver.writes[(thread, ns, cid)][(task_id, idx)] = (
                    task_id,
                    channel,
                    (v_t, _unb64(v_b)),
                    path,
                )
            for ns, channel, version, v_t, v_b in raw["blobs"]:
                saver.blobs[(thread, ns, channel, version)] = (v_t, _unb64(v_b))
        except (KeyError, TypeError, ValueError):
            return None
        return saver, thread


@dataclass(frozen=True)
class _Checkpoint:
    graph: Mapping[str, object]
    pending: tuple[PendingCall, ...]
    client_calls: frozenset[str]
    tainted_by: str | None
    allowed_mcp_server_ids: tuple[str, ...] | None

    def to_json(self) -> dict[str, object]:
        return {
            "harness": HARNESS_NAME,
            "version": CHECKPOINT_VERSION,
            "graph": dict(self.graph),
            "pending": [
                {
                    "toolCallId": p.tool_call_id,
                    "toolName": p.tool_name,
                    "args": p.args,
                    "client": p.tool_call_id in self.client_calls,
                }
                for p in self.pending
            ],
            "taintedBy": self.tainted_by,
            "allowedMcpServerIds": (
                None if self.allowed_mcp_server_ids is None else list(self.allowed_mcp_server_ids)
            ),
        }

    @staticmethod
    def parse(raw: object) -> _Checkpoint | None:
        if not isinstance(raw, Mapping) or raw.get("harness") != HARNESS_NAME:
            return None
        if raw.get("version") != CHECKPOINT_VERSION:
            return None
        graph, pending = raw.get("graph"), raw.get("pending")
        if not isinstance(graph, Mapping) or not isinstance(pending, list) or not pending:
            return None
        calls: list[PendingCall] = []
        client: set[str] = set()
        for p in pending:
            if not isinstance(p, Mapping):
                return None
            cid, name, args = p.get("toolCallId"), p.get("toolName"), p.get("args")
            if not isinstance(cid, str) or not isinstance(name, str):
                return None
            calls.append(PendingCall(cid, name, dict(args) if isinstance(args, dict) else {}))
            if p.get("client") is True:
                client.add(cid)
        tainted = raw.get("taintedBy")
        allowed = raw.get("allowedMcpServerIds")
        return _Checkpoint(
            graph=graph,
            pending=tuple(calls),
            client_calls=frozenset(client),
            tainted_by=tainted if isinstance(tainted, str) else None,
            allowed_mcp_server_ids=(
                tuple(s for s in allowed if isinstance(s, str))
                if isinstance(allowed, list)
                else None
            ),
        )


def checkpoint_size(checkpoint: Mapping[str, object]) -> int:
    """The bytes a checkpoint takes as stored (compact JSON)."""
    return len(json.dumps(checkpoint, separators=(",", ":")).encode("utf-8"))


# --- History, tools -----------------------------------------------------------------------


def to_langchain(messages: Sequence[Mapping[str, Any]]) -> list[BaseMessage]:
    """Anthropic message dicts (`history.to_anthropic` + `normalize`) as
    LangChain messages: a user turn's `tool_result` blocks become
    `ToolMessage`s, then its other blocks one `HumanMessage`; an
    assistant turn keeps its blocks (thinking, text, `tool_use`) with
    `tool_calls` mirroring its `tool_use` blocks."""
    out: list[BaseMessage] = []
    for m in messages:
        content = m.get("content")
        if m.get("role") == "assistant":
            if isinstance(content, str):
                out.append(AIMessage(content=content))
                continue
            blocks = [dict(b) for b in (content or []) if isinstance(b, Mapping)]
            calls = [
                {
                    "id": str(b.get("id") or ""),
                    "name": str(b.get("name") or ""),
                    "args": dict(b["input"]) if isinstance(b.get("input"), dict) else {},
                }
                for b in blocks
                if b.get("type") == "tool_use"
            ]
            out.append(AIMessage(content=blocks, tool_calls=calls))  # type: ignore[arg-type]
            continue
        if isinstance(content, str):
            out.append(HumanMessage(content=content))
            continue
        rest: list[dict[str, Any]] = []
        for b in content or []:
            if not isinstance(b, Mapping):
                continue
            if b.get("type") == "tool_result":
                result = b.get("content")
                out.append(
                    ToolMessage(
                        content=result if isinstance(result, (str, list)) else "",
                        tool_call_id=str(b.get("tool_use_id") or ""),
                        status="error" if b.get("is_error") is True else "success",
                    )
                )
            else:
                rest.append(dict(b))
        if rest:
            out.append(HumanMessage(content=rest))  # type: ignore[arg-type]
    return out


async def _never_runs(**_kwargs: Any) -> str:
    raise RuntimeError("deep agent tools run in the bridge middleware")


def _lc_tool(descriptor: ToolDescriptor) -> StructuredTool:
    """A schema carrier: the model sees the descriptor's name, description
    and JSON schema exactly; the bridge runs the call."""
    return StructuredTool(
        name=descriptor.name,
        description=descriptor.description or descriptor.name,
        args_schema=dict(descriptor.input_schema),
        coroutine=_never_runs,
    )


def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for b in content if isinstance(content, list) else []:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, Mapping) and isinstance(b.get("text"), str):
            parts.append(b["text"])
    return "".join(parts)


def _anthropic_usage(usage: Mapping[str, Any] | None) -> dict[str, int] | None:
    """LangChain's `usage_metadata` (input = the whole prompt) as Anthropic
    counts (input = what was neither read from nor written to the cache)."""
    if not usage:
        return None
    details = usage.get("input_token_details") or {}
    cached = int(details.get("cache_read") or 0)
    written = int(details.get("cache_creation") or 0)
    total = int(usage.get("input_tokens") or 0)
    return {
        "input_tokens": max(total - cached - written, 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cache_read_input_tokens": cached,
        "cache_creation_input_tokens": written,
    }


def _turn_can_think(messages: Sequence[BaseMessage]) -> bool:
    """`native_harness._turn_can_think` on LangChain messages: with thinking
    on, every assistant turn continuing the current tool-use turn must
    open with a thinking block."""
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return True
        if isinstance(m, AIMessage):
            content = m.content
            first = content[0] if isinstance(content, list) and content else None
            if not isinstance(first, Mapping) or first.get("type") not in (
                "thinking",
                "redacted_thinking",
            ):
                return False
    return True


# --- The bridge middleware ------------------------------------------------------------------


class _StepBudgetSpent(Exception):
    """`maxSteps` model calls were made and the model wants another."""


@dataclass
class _Turn:
    """What the bridge shares with the adapter for one run."""

    api_id: str
    max_steps: int
    tools: Mapping[str, ToolDescriptor]
    gated: frozenset[str]
    client_names: frozenset[str]
    offer_tools: bool
    run_tools: RunToolContext
    meter: UsageMeter
    tainted_by: str | None
    max_parallel_subagents: int = MAX_PARALLEL_SUBAGENTS
    model_calls: int = 0
    executed: list[str] = field(default_factory=list)


class _Bridge(AgentMiddleware):
    """Runs our tools, gates them with `interrupt()`, counts model calls,
    and reports each model call / tool run to the event stream. The main
    agent and the sub-agent each have one (`sub`), sharing the run's
    `_Turn`: one model-call budget, one taint, one set of gates."""

    def __init__(self, turn: _Turn, *, sub: bool = False) -> None:
        super().__init__()
        self._turn = turn
        self._sub = sub

    @property
    def name(self) -> str:
        return "HummingbirdBridge"

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        turn = self._turn
        if turn.model_calls >= turn.max_steps:
            raise _StepBudgetSpent
        turn.model_calls += 1
        if not turn.offer_tools:
            request = request.override(tools=[])
        write = get_stream_writer()
        write({"k": "model_start", "sub": self._sub})
        response = await handler(request)
        messages = getattr(response, "result", None) or []
        message = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        if message is not None:
            turn.meter.add_anthropic(turn.api_id, _anthropic_usage(message.usage_metadata))
            if not message.response_metadata.get("stop_reason"):
                # Cut before it said it was done (H28).
                raise IncompleteStreamError(turn.api_id)
            write(
                {
                    "k": "model_end",
                    "calls": [(c["id"], c["name"], dict(c["args"])) for c in message.tool_calls],
                }
            )
        return response

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        turn = self._turn
        call = request.tool_call
        call_id, name = str(call["id"]), str(call["name"])
        args = dict(call.get("args") or {})
        context = replace(turn.run_tools, tainted_by=turn.tainted_by)
        if name in turn.gated:
            # Pauses the run (GraphInterrupt) until a resume answers it;
            # then returns that answer: `{"status", "payload"}`.
            raw = interrupt({"toolCallId": call_id, "toolName": name, "args": args})
            answer = _resume_answer(call_id, raw)
            run, ran = await answer_call(
                PendingCall(call_id, name, args),
                answer,
                turn.tools,
                name in turn.client_names,
                None,
                context,
            )
        elif name in turn.tools:
            run = await execute_tool(turn.tools[name], name, args, context)
            ran = True
        elif name == PLAN_TOOL:
            # The list is the `plan` event; the model still gets the
            # tool's own result (and the state its `todos`).
            result = await handler(request)
            todos = _command_update(result).get("todos")
            if isinstance(todos, list):
                get_stream_writer()({"k": "plan", "todos": todos})
            return result
        elif name == TASK_TOOL:
            return await self._task(request, handler, call_id, args)
        else:
            # deepagents' own tool (`read_file`): its result passes
            # through as it is (a `Command` keeps its state update).
            result = await handler(request)
            message = _tool_message(result)
            text = _text_of(message.content) if message is not None else ""
            is_error = message is not None and message.status == "error"
            get_stream_writer()(
                {
                    "k": "tool_run",
                    "id": call_id,
                    "name": name,
                    "run": ToolRun(text, text[:200], is_error),
                }
            )
            return result
        if ran:
            turn.executed.append(name)
            if turn.tainted_by is None and name not in TRUSTED_TOOLS:
                turn.tainted_by = name
        get_stream_writer()({"k": "tool_run", "id": call_id, "name": name, "run": run})
        return ToolMessage(
            content=run.text,
            tool_call_id=call_id,
            name=name,
            status="error" if run.is_error else "success",
        )

    async def _task(
        self,
        request: Any,
        handler: Callable[[Any], Awaitable[Any]],
        call_id: str,
        args: Mapping[str, Any],
    ) -> Any:
        """A `task` call: the sub-agent runs inside `handler` (deepagents'
        tool), between a `handoff` enter and exit. A sub-agent that pauses
        (a gated call: `GraphInterrupt`) or fails leaves its enter open —
        the stream's close ends it (RUN_EVENTS.md § 6.4)."""
        write = get_stream_writer()
        cap = self._turn.max_parallel_subagents
        if _task_index(request, call_id) >= cap:
            refusal = _too_many_subagents(cap)
            run = ToolRun(refusal, refusal, True)
            write({"k": "tool_run", "id": call_id, "name": TASK_TOOL, "run": run})
            return ToolMessage(
                content=run.text, tool_call_id=call_id, name=TASK_TOOL, status="error"
            )
        known = args.get("subagent_type") == SUBAGENT_NAME
        if known:
            subgoal = args.get("description")
            write(
                {
                    "k": "handoff",
                    "phase": "enter",
                    "id": call_id,
                    "subgoal": subgoal if isinstance(subgoal, str) else None,
                }
            )
        result = await handler(request)
        if known:
            write({"k": "handoff", "phase": "exit", "id": call_id})
        message = _tool_message(result)
        text = _text_of(message.content) if message is not None else ""
        is_error = message is None or message.status == "error"
        write(
            {
                "k": "tool_run",
                "id": call_id,
                "name": TASK_TOOL,
                "run": ToolRun(text, text[:200], is_error),
            }
        )
        return result


def _task_index(request: Any, call_id: str) -> int:
    """Where `call_id` sits among the `task` calls of the model turn that
    made it (0 when the turn isn't found)."""
    state = getattr(request, "state", None)
    messages = state.get("messages") if isinstance(state, Mapping) else None
    for m in reversed(messages or []):
        if isinstance(m, AIMessage) and any(c["id"] == call_id for c in m.tool_calls):
            ids = [c["id"] for c in m.tool_calls if c["name"] == TASK_TOOL]
            return ids.index(call_id)
    return 0


def _command_update(result: object) -> Mapping[str, Any]:
    update = result.update if isinstance(result, Command) else None
    return update if isinstance(update, Mapping) else {}


def _tool_message(result: object) -> ToolMessage | None:
    """A tool handler's `ToolMessage` — itself, or the one a `Command`
    writes."""
    if isinstance(result, ToolMessage):
        return result
    messages = _command_update(result).get("messages")
    for m in messages if isinstance(messages, list) else []:
        if isinstance(m, ToolMessage):
            return m
    return None


def _plan_items(todos: Sequence[object]) -> tuple[PlanItem, ...]:
    """deepagents' todo list (`[{content, status}]`) as our plan: ids are
    the 1-based positions, statuses map one to one (an unknown one is
    `pending`)."""
    items: list[PlanItem] = []
    for i, todo in enumerate(todos):
        if not isinstance(todo, Mapping):
            continue
        status = todo.get("status")
        items.append(
            PlanItem(
                id=str(i + 1),
                text=str(todo.get("content") or ""),
                status=cast(PlanItemStatus, status if status in _PLAN_STATUSES else "pending"),
            )
        )
    return tuple(items)


def _resume_answer(call_id: str, raw: object) -> ResumeAnswer | None:
    if not isinstance(raw, Mapping):
        return None
    status = raw.get("status")
    if status not in ("resolved", "cancelled"):
        return None
    return ResumeAnswer(interrupt_id=call_id, status=status, payload=raw.get("payload"))


class _NoPromptCaching(AgentMiddleware):
    """Takes the place (by name) of deepagents' Anthropic prompt-caching
    middleware on a non-Anthropic route."""

    @property
    def name(self) -> str:
        return "AnthropicPromptCachingMiddleware"


# --- The adapter ----------------------------------------------------------------------------


@dataclass
class _Done:
    error: BaseException | None = None


class DeepHarness:
    """`HarnessAdapter` for the `deep` agent (see the module docstring).
    Build it with `build_deep_harness`."""

    name = HARNESS_NAME

    def __init__(
        self,
        *,
        client_factory: ClientFactory,
        checkpoint_max_bytes: int,
        build_tools: ToolsetBuilder | None = None,
        hooks: HarnessHooks = DEFAULT_HOOKS,
        pool_provider: PoolProvider = _default_pool,
        consume_budget: BudgetPolicy | None = None,
        suggestions: bool = True,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        default_max_steps: int = DEEP_DEFAULT_MAX_STEPS,
        max_parallel_subagents: int = MAX_PARALLEL_SUBAGENTS,
    ) -> None:
        self._client_factory = client_factory
        self._checkpoint_max_bytes = checkpoint_max_bytes
        self._build_tools = build_tools
        self._hooks = hooks
        self._pool_provider = pool_provider
        self._budget = consume_budget
        self._suggestions = suggestions
        self._max_tokens = max_tokens
        self._default_max_steps = default_max_steps
        self._max_parallel_subagents = max_parallel_subagents

    async def run(
        self, run_input: RunInput, emitter: RunEmitter, cancel: CancelSignal
    ) -> HarnessResult:
        meter = UsageMeter()
        try:
            return await self._run(run_input, emitter, cancel, meter)
        except Exception as exc:
            logger.exception("deep_harness.crashed", run_id=run_input.run_id, error=str(exc))
            return HarnessResult(
                Failed("unknown", "The agent failed unexpectedly.", usage=meter.totals())
            )

    async def _run(
        self, run_input: RunInput, emitter: RunEmitter, cancel: CancelSignal, meter: UsageMeter
    ) -> HarnessResult:
        if run_input.mode != "interactive":
            return HarnessResult(
                Failed("unsupported", "The deep agent runs chat turns only, not background tasks.")
            )
        paused: _Checkpoint | None = None
        if run_input.resume:
            paused = _Checkpoint.parse(run_input.previous_checkpoint)
            if paused is None:
                return HarnessResult(
                    Failed(
                        "invalid_state",
                        "This paused turn can't be resumed: its saved state is gone. "
                        "Send the message again.",
                    )
                )
            run_input = _keep_allow_list(run_input, paused.allowed_mcp_server_ids)
        opts = parse_run_options(run_input.options)
        hooks = self._hooks
        ctx = _hook_context(
            run_input,
            opts,
            emitter=emitter,
            cancel=cancel,
            usage=meter,
            pool_provider=self._pool_provider,
            budget=self._budget,
        )
        try:
            model = await hooks.resolve_model(run_input, opts, ctx)
        except UnknownModelError as exc:
            return HarnessResult(Failed(exc.code, str(exc)))
        target = model.target or get_model_allowlist().default_target
        client = self._client_factory(target)
        if client is None:
            return HarnessResult(
                Failed(
                    "unavailable",
                    f"No provider for {model.catalog_id or 'the default model'} is configured "
                    "on the agent service.",
                )
            )
        if cancel.is_set():
            return HarnessResult(Cancelled())

        if opts.ephemeral:
            toolset = Toolset(tools={}, gated=frozenset())
        else:
            toolset = (
                await self._build_tools(run_input)
                if self._build_tools is not None
                else await build_toolset(hooks.tool_contributors, run_input, opts, ctx)
            )
        tools = dict(toolset.tools)
        client_tools = {} if opts.ephemeral else _client_tools(run_input.tools, set(tools))
        tools.update(client_tools)
        offer_tools = not opts.ephemeral and get_model_allowlist().supports_tools(model.catalog_id)
        if not offer_tools:
            tools, client_tools = {}, {}
        client_names = frozenset(client_tools)
        if paused is not None:
            # The paused calls wait for these answers whatever this run's
            # configuration says: a client tool the client didn't resend is
            # still one, and an approval dropped since is still asked for.
            client_names |= {
                p.tool_name for p in paused.pending if p.tool_call_id in paused.client_calls
            }
        gated = HITL_TOOLS | opts.require_approval_for | toolset.gated | client_names
        if paused is not None:
            gated |= {p.tool_name for p in paused.pending}

        history = run_input.messages
        if paused is not None:
            restored = RunSaver.restore(paused.graph)
            if restored is None:
                return HarnessResult(
                    Failed("invalid_state", "This paused turn's saved state is unreadable.")
                )
            saver, thread = restored
            tainted = paused.tainted_by or seed_taint(hooks.taint_seeds, run_input, opts, ctx, [])
        else:
            saver, thread = RunSaver(), _THREAD
            tainted = seed_taint(hooks.taint_seeds, run_input, opts, ctx, history)

        system = await build_system_prompt(hooks.prompt_sections, run_input, opts, ctx)
        max_steps = (
            opts.max_steps
            if run_input.options.get("maxSteps") is not None
            else self._default_max_steps
        )
        turn = _Turn(
            api_id=model.api_id,
            max_steps=max_steps,
            tools=tools,
            gated=gated,
            client_names=client_names,
            offer_tools=offer_tools,
            run_tools=ctx.run_tools,
            meter=meter,
            tainted_by=tainted,
            max_parallel_subagents=self._max_parallel_subagents,
        )
        config: dict[str, Any] = {
            "configurable": {"thread_id": thread},
            "recursion_limit": 10 * max_steps + 25,
        }

        thinking = thinking_params(model.catalog_id, opts.reasoning_effort)

        def graph_for(think: bool) -> Any:
            chat = _chat_model(
                target,
                client,
                max_tokens=(
                    max(self._max_tokens, thinking.max_tokens)
                    if thinking and think
                    else self._max_tokens
                ),
                thinking=thinking.thinking if thinking and think else None,
            )
            lc_tools = [_lc_tool(d) for d in tools.values()]
            no_caching: list[Any] = (
                [] if target.provider == ANTHROPIC_DIRECT else [_NoPromptCaching()]
            )
            # The one sub-agent: the run's model, tools, gates and prompt,
            # our bridge (so its calls run, pause and stream as the main
            # agent's do); no planning and no `task` (depth 1). Passing it
            # by deepagents' default name replaces the default one.
            subagent: SubAgent = {
                "name": SUBAGENT_NAME,
                "description": _SUBAGENT_DESCRIPTION,
                "system_prompt": f"{system}\n\n{_SUBAGENT_FRAMING}"
                if system
                else _SUBAGENT_FRAMING,
                "model": chat,
                "tools": lc_tools,
                "middleware": cast(
                    "list[AgentMiddleware]",
                    [
                        FilesystemMiddleware(backend=StateBackend(), tools=list(_FS_TOOLS)),
                        _Bridge(turn, sub=True),
                        *no_caching,
                    ],
                ),
            }
            return create_deep_agent(
                model=chat,
                tools=lc_tools,
                system_prompt=system,
                middleware=[
                    FilesystemMiddleware(backend=StateBackend(), tools=list(_FS_TOOLS)),
                    TodoListMiddleware(),
                    _Bridge(turn),
                    *no_caching,
                ],
                subagents=[subagent],
                backend=StateBackend(),
                checkpointer=saver,
            )

        graph_input: Any
        if paused is not None:
            graph = graph_for(True)
            state = await graph.aget_state(config)
            if thinking is not None and not _turn_can_think(state.values.get("messages") or []):
                graph = graph_for(False)
            open_ids: dict[str, str] = {
                str(i.value.get("toolCallId")): str(i.id)
                for i in state.interrupts
                if isinstance(i.value, Mapping)
            }
            if not open_ids or any(p.tool_call_id not in open_ids for p in paused.pending):
                return HarnessResult(
                    Failed("invalid_state", "This paused turn's saved state doesn't match it.")
                )
            answers = {a.interrupt_id: a for a in run_input.resume}
            # Every check that can refuse the answers is behind us: record
            # that they are applied before the first takes effect (Q63).
            if cancel.is_set():
                return HarnessResult(Cancelled())
            if run_input.apply_answers is not None:
                try:
                    applying = await run_input.apply_answers()
                except Exception as exc:
                    logger.warning(
                        "deep_harness.apply_answers_failed", run_id=run_input.run_id, error=str(exc)
                    )
                    return HarnessResult(Failed("unknown", APPLY_FAILED_MESSAGE))
                if not applying:
                    return HarnessResult(Cancelled())
            graph_input = Command(
                resume={
                    lg_id: _answer_json(answers.get(call_id)) for call_id, lg_id in open_ids.items()
                }
            )
        else:
            messages = normalize(to_anthropic(history))
            messages = add_turn_content(
                messages, len(messages) - 1, ctx.scratch.get(TURN_CONTENT_KEY)
            )
            graph = graph_for(True)
            graph_input = {"messages": to_langchain(messages)}

        outcome = await self._drive(
            graph, graph_input, config, emitter, cancel, turn, resuming=paused is not None
        )
        usage = meter.totals()
        if isinstance(outcome, Cancelled):
            return HarnessResult(Cancelled(usage=usage))
        if isinstance(outcome, Failed):
            return HarnessResult(Failed(outcome.code, outcome.message, usage=usage))
        text, step_open = outcome
        state = await graph.aget_state(config)
        if state.interrupts:
            if step_open:
                await emitter.end_step()
            return self._interrupted(state, saver, thread, turn, opts.allowed_mcp_server_ids)
        if self._suggestions and not opts.ephemeral:
            await self._suggest(history, text, emitter, cancel, meter)
        if step_open:
            await emitter.end_step()
        result = LoopResult(
            outcome=LoopSucceeded(),
            text=text,
            tainted_by=turn.tainted_by,
            usage=meter.totals(),
            executed=tuple(turn.executed),
        )
        data = await hooks.post_success(run_input, opts, ctx, result)
        return HarnessResult(Succeeded(data, usage=meter.totals()))

    def _interrupted(
        self,
        state: Any,
        saver: RunSaver,
        thread: str,
        turn: _Turn,
        allowed_mcp: tuple[str, ...] | None,
    ) -> HarnessResult:
        waiting = {
            i.value.get("toolCallId"): i.value
            for i in state.interrupts
            if isinstance(i.value, Mapping)
        }
        last_ai = next(
            (m for m in reversed(state.values.get("messages") or []) if isinstance(m, AIMessage)),
            None,
        )
        order = [c["id"] for c in last_ai.tool_calls] if last_ai is not None else []
        ids = [cid for cid in order if cid in waiting] + [
            cid for cid in waiting if cid not in order
        ]
        pending = tuple(
            PendingCall(
                str(cid),
                str(waiting[cid].get("toolName") or ""),
                dict(waiting[cid].get("args") or {}),
            )
            for cid in ids
        )
        checkpoint = _Checkpoint(
            graph=saver.export_thread(thread),
            pending=pending,
            client_calls=frozenset(
                c.tool_call_id for c in pending if c.tool_name in turn.client_names
            ),
            tainted_by=turn.tainted_by,
            allowed_mcp_server_ids=allowed_mcp,
        ).to_json()
        size = checkpoint_size(checkpoint)
        usage = turn.meter.totals()
        if size > self._checkpoint_max_bytes:
            logger.warning("deep_harness.checkpoint_too_large", bytes=size)
            return HarnessResult(
                Failed(
                    "checkpoint_too_large",
                    f"This turn's saved state ({size} bytes) is over the server's limit "
                    f"({self._checkpoint_max_bytes}), so it can't wait for an answer. "
                    "Start a new chat or trim the attachments.",
                    usage=usage,
                )
            )
        return HarnessResult(
            Interrupted(tuple(_pending_interrupt(c, turn.client_names) for c in pending)),
            checkpoint=checkpoint,
        )

    async def _drive(
        self,
        graph: Any,
        graph_input: Any,
        config: dict[str, Any],
        emitter: RunEmitter,
        cancel: CancelSignal,
        turn: _Turn,
        *,
        resuming: bool,
    ) -> tuple[str, bool] | Failed | Cancelled:
        """Run the graph in a task of its own and emit what it streams, in
        order. Returns `(text, step_open)` when the graph stopped (done or
        interrupted), else how it ended. A resume's answered calls run in
        a step of their own, as on the native harness. A sub-agent's work
        stays in the step of the `task` call that started it: its model
        calls open no step and its tokens are not streamed (only its tool
        calls and the report the parent gets, as the `task` result)."""
        queue: asyncio.Queue[tuple[tuple[str, ...], str, Any] | _Done] = asyncio.Queue()

        async def produce() -> None:
            try:
                stream: AsyncIterator[tuple[tuple[str, ...], str, Any]] = graph.astream(
                    graph_input, config, stream_mode=["messages", "custom"], subgraphs=True
                )
                async for item in stream:
                    queue.put_nowait(item)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                queue.put_nowait(_Done(exc))
                return
            queue.put_nowait(_Done())

        producer = asyncio.ensure_future(produce())
        waiter = asyncio.ensure_future(cancel.wait())
        text: list[str] = []
        step_open = False
        # Inline sub-agents entered and not yet exited, in enter order, and
        # those whose exit waits for a later one's (`_exit_handoffs`).
        open_subagents: list[str] = []
        finished: set[str] = set()
        if resuming:
            await emitter.start_step()
            step_open = True

        async def stop() -> Cancelled:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)
            if step_open:
                await emitter.end_step()
            return Cancelled()

        try:
            while True:
                if cancel.is_set():
                    return await stop()
                get = asyncio.ensure_future(queue.get())
                await asyncio.wait({get, waiter}, return_when=asyncio.FIRST_COMPLETED)
                if not get.done():
                    get.cancel()
                    return await stop()
                item = get.result()
                if cancel.is_set():
                    return await stop()
                if isinstance(item, _Done):
                    if item.error is None:
                        return "".join(text), step_open
                    if step_open:
                        await emitter.end_step()
                    return _failure(item.error, turn)
                ns, mode, chunk = item
                if mode == "custom" and isinstance(chunk, Mapping):
                    kind = chunk.get("k")
                    if kind == "model_start":
                        if chunk.get("sub"):
                            continue  # a sub-agent's call: inside the current step
                        if step_open:
                            await emitter.end_step()
                        await emitter.start_step()
                        step_open = True
                    elif kind == "model_end":
                        for call_id, name, args in chunk.get("calls") or ():
                            if name == PLAN_TOOL:
                                continue  # shown as the plan
                            await emitter.tool_input(
                                tool_call_id=call_id, tool_name=name, args=args
                            )
                    elif kind == "tool_run":
                        await emit_tool_run(
                            emitter,
                            tool_call_id=chunk["id"],
                            tool_name=chunk["name"],
                            run=chunk["run"],
                        )
                    elif kind == "plan":
                        await emitter.emit(PlanEvent, items=_plan_items(chunk["todos"]))
                    elif kind == "handoff" and chunk.get("phase") == "enter":
                        open_subagents.append(chunk["id"])
                        await emitter.handoff(
                            agent=SUBAGENT_NAME, phase="enter", subgoal=chunk.get("subgoal")
                        )
                    elif kind == "handoff":
                        finished.add(chunk["id"])
                        await _exit_handoffs(emitter, open_subagents, finished)
                elif mode == "messages":
                    if ns:
                        continue  # a sub-agent's tokens: not the answer
                    message, meta = chunk
                    if not isinstance(message, AIMessageChunk) or not isinstance(meta, Mapping):
                        continue
                    if meta.get("langgraph_node") != "model":
                        continue  # e.g. a summarization call
                    for channel, delta in _deltas(message.content):
                        if channel == "text":
                            text.append(delta)
                        await emitter.token(delta, channel=channel)
        finally:
            waiter.cancel()
            if not producer.done():
                producer.cancel()
                await asyncio.gather(producer, return_exceptions=True)

    async def _suggest(
        self,
        history: Sequence[Mapping[str, object]],
        text: str,
        emitter: RunEmitter,
        cancel: CancelSignal,
        meter: UsageMeter,
    ) -> None:
        """Follow-up chips after the answer, as on the native harness (on
        the default model's provider). Decoration: failures yield nothing."""
        client = self._client_factory(None)
        if client is None or cancel.is_set() or not text.strip():
            return
        waiter = asyncio.ensure_future(cancel.wait())
        try:
            values = await race_cancel(
                generate_suggestions(
                    client=client,
                    user_text=last_user_text(history),
                    assistant_reply=text,
                    usage=meter,
                ),
                waiter,
            )
        except CancelRequested:
            return
        finally:
            waiter.cancel()
        if values:
            await emitter.emit(SuggestionsEvent, values=tuple(values))


async def _exit_handoffs(emitter: RunEmitter, open_ids: list[str], finished: set[str]) -> None:
    """Emit the `handoff` exits that can be: an inline `exit` closes the
    most recent open `enter` of its agent (RUN_EVENTS.md § 3.2), so a
    sub-agent that ends before one started after it waits for that one."""
    while open_ids and open_ids[-1] in finished:
        finished.discard(open_ids.pop())
        await emitter.handoff(agent=SUBAGENT_NAME, phase="exit")


def _deltas(content: object) -> list[tuple[Any, str]]:
    """A message chunk's `(channel, text)` pieces: text, and reasoning
    from thinking blocks."""
    if isinstance(content, str):
        return [("text", content)] if content else []
    out: list[tuple[Any, str]] = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, Mapping):
            continue
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str) and block["text"]:
            out.append(("text", block["text"]))
        elif kind == "thinking" and isinstance(block.get("thinking"), str) and block["thinking"]:
            out.append(("reasoning", block["thinking"]))
    return out


def _failure(exc: BaseException, turn: _Turn) -> Failed:
    if isinstance(exc, (_StepBudgetSpent, GraphRecursionError)):
        return Failed(
            "max_steps",
            f"Chat exceeded {turn.max_steps} tool-use iterations without producing a final answer.",
        )
    logger.warning("deep_harness.stream_failed", error=str(exc), error_type=type(exc).__name__)
    return Failed(categorize_provider_error(exc), str(exc) or "Chat stream failed.")


def _answer_json(answer: ResumeAnswer | None) -> dict[str, object]:
    """What `interrupt()` returns to the bridge: plain JSON (it is written
    into the thread). No answer for an open interrupt = cancelled."""
    if answer is None:
        return {"status": "cancelled", "payload": None}
    return {"status": answer.status, "payload": answer.payload}


def _keep_allow_list(run_input: RunInput, paused: tuple[str, ...] | None) -> RunInput:
    """The resume's options with the paused run's MCP allow-list applied:
    narrowed by the resume's own, never widened (Q51)."""
    if paused is None:
        return run_input
    asked = parse_run_options(run_input.options).allowed_mcp_server_ids
    kept = [s for s in paused if asked is None or s in asked]
    return replace(run_input, options={**run_input.options, "allowedMcpServerIds": kept})


def _chat_model(
    target: ModelTarget,
    client: AsyncAnthropicClient,
    *,
    max_tokens: int,
    thinking: dict[str, Any] | None,
) -> ChatAnthropic:
    """A `ChatAnthropic` on the route's own SDK client. OpenRouter's backup
    models (Q118) go in `extra_body`, as `model_routes._WithFallbacks` adds
    them on the native path."""
    kwargs: dict[str, Any] = {
        "model": target.api_id,
        "api_key": _UNUSED_KEY,
        "async_client": client,
        "max_tokens": max_tokens,
        "max_retries": 0,
    }
    if thinking is not None:
        kwargs["thinking"] = thinking
    if target.fallbacks:
        kwargs["model_kwargs"] = {"extra_body": {"models": list(target.fallbacks)}}
    return ChatAnthropic(**kwargs)


# --- Factory ---------------------------------------------------------------------------------


def _route_client(target: ModelTarget | None) -> AsyncAnthropicClient | None:
    """The target's provider SDK client — the raw one: LangChain calls
    `messages.with_raw_response`, which `model_routes._WithFallbacks`
    does not wrap (the fallbacks go in `extra_body` instead)."""
    allowlist = get_model_allowlist()
    resolved = target or allowlist.default_target
    provider = allowlist.providers.get(resolved.provider) if resolved.provider else None
    return client_for(provider)  # type: ignore[no-any-return]


def stub_client_factory() -> ClientFactory:
    """Model-free clients for `RUNS_STUB_HARNESS=true` (the conformance
    suite, the e2e smoke): the real graph and adapter, over an in-process
    transport whose every call streams one text answer, "Deep stub reply
    to: <the last user text>"."""
    import httpx2
    from anthropic import AsyncAnthropic

    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content or b"{}")
        last = ""
        for m in reversed(body.get("messages") or []):
            if m.get("role") == "user":
                last = _text_of(m.get("content"))
                if last:
                    break
        return httpx2.Response(
            200,
            content=_stub_sse(f"Deep stub reply to: {last}"),
            headers={"content-type": "text/event-stream"},
        )

    client = AsyncAnthropic(
        api_key="stub",
        base_url="http://deep-stub.invalid",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )

    def factory(_target: ModelTarget | None) -> AsyncAnthropicClient | None:
        return cast("AsyncAnthropicClient", client)

    return factory


def _stub_sse(text: str) -> bytes:
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_stub",
                "type": "message",
                "role": "assistant",
                "model": "stub",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 1},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def build_deep_harness(
    settings: Settings,
    *,
    client_factory: ClientFactory | None = None,
    build_tools: ToolsetBuilder | None = None,
    pool_provider: PoolProvider | None = None,
    hooks: HarnessHooks | None = None,
    consume_budget: BudgetPolicy | None = None,
    suggestions: bool | None = None,
) -> DeepHarness:
    """The `deep` agent's adapter. `client_factory`: the SDK client per
    model target (tests pass one over a mock transport); default — the
    route's provider client, or the model-free stub under
    `RUNS_STUB_HARNESS=true`. `consume_budget`: the per-IP tool budgets,
    shared with the standard agent (`agents.build_agent_harnesses`).
    `suggestions`: follow-up chips (default: on, off under the stub)."""
    stub = settings.RUNS_STUB_HARNESS
    factory = client_factory or (stub_client_factory() if stub else _route_client)
    return DeepHarness(
        client_factory=factory,
        checkpoint_max_bytes=settings.RUNS_CHECKPOINT_MAX_BYTES,
        build_tools=build_tools,
        hooks=hooks or DEFAULT_HOOKS,
        pool_provider=pool_provider or _default_pool,
        consume_budget=(
            consume_budget if consume_budget is not None else ToolBudgets.from_settings(settings)
        ),
        suggestions=(not stub) if suggestions is None else suggestions,
        default_max_steps=settings.DEEP_DEFAULT_MAX_STEPS,
        max_parallel_subagents=settings.DEEP_MAX_PARALLEL_SUBAGENTS,
    )
