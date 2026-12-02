"""The `claude-sdk` agent — the Claude Agent SDK behind `HarnessAdapter`.

Harness trials wave 6 (`docs/PLAN-harness-trials.md`, H3/H4/H9/H16/H18/
H19/H23-H25). Each run drives one **Claude Code CLI session** — the
subprocess the SDK (`claude-agent-sdk`, pinned exactly; the `claude-sdk`
extra) bundles — with our backend tools as in-process SDK tools, and
maps what it streams onto the same `RunEmitter` calls the native harness
makes, so the browser can't tell the agents apart (Q8). Interactive runs
only (H3; `runs/agents.py` refuses a background one, and so does `run`).

**One session per run, locked down (H25).** The session runs in a fresh
temp directory (its `cwd`, `HOME` and `CLAUDE_CONFIG_DIR`), removed after
the run; no built-in tools (`tools=[]`: only ours reach the API request),
no settings / CLAUDE.md / skills discovery (`setting_sources=[]`,
`skills=[]`, `strict_mcp_config`), bundled skills and auto memory off,
the CLI's non-essential network traffic, telemetry, error reporting and
updater off. Its environment is built explicitly (`session_env`): every
variable of agent-py's own environment is blanked except a short list of
harmless ones, so no host credential (an `ANTHROPIC_API_KEY`, a Claude
login, any agent-py secret) reaches the CLI — only the run's provider
key. Thinking follows the chat's reasoning effort (`thinking_params`):
off unless asked, though the CLI's default is on. Each live session costs
~220 MB RSS and ~0.5 s to start; `CLAUDE_SDK_MAX_SESSIONS` caps them
(`CappedHarness`, `503 harness_busy`, H16/H24).

**Model routing.** The run's catalog model goes to its provider
(`model_routes.py`) through the CLI's own variables: Anthropic directly
with `ANTHROPIC_API_KEY`; any other provider (all speak the Anthropic
Messages format) with `ANTHROPIC_BASE_URL` (its base without `/v1`),
`ANTHROPIC_AUTH_TOKEN` = its key and `ANTHROPIC_API_KEY=""`; every model
variable the CLI reads names the provider's model id, so nothing it calls
in the background goes elsewhere. (OpenRouter's backup `models` list
can't be passed: the first model only.)

**Input.** The browser owns the history (Q15) and a session starts
fresh each run, so the history before the last user message is given to
the model as one rendered block at the start of that message (images and
documents kept as blocks), followed by the message itself and any media
a prompt section loaded (`TURN_CONTENT_KEY`). The system prompt is the
native harness's (the same prompt sections); the CLI's own coding prompt
is replaced.

**Tools (H4).** The run's toolset is the native harness's (skills,
`askUser` / `renderUI`, MCP, memory, client tools), each exposed as an SDK
tool on one in-process MCP server (`mcp__hb__<name>`), every one marked
`readOnlyHint` so a batch runs in parallel (the CLI runs tools
concurrently only then). A `PreToolUse` hook sees each call first: a
call that waits for the user (`input_policy.pauses_for_input`: approval-
gated, `askUser`, `renderUI`, a client tool) is **deferred**; the rest
are allowed and run our `ToolDescriptor`, which emits `tool_output` and
any `tool_image` / `tool_file` / `code_result` / `mcp_app` part
(`chat_loop.emit_tool_run`). `tool_input` is emitted when the call's
assistant message arrives, before its tool runs.

**Interrupts (H18).** Deferring stops the session after the batch's
other calls finish; the run ends `Interrupted` with one interrupt per
deferred call (classified as the native harness does). The checkpoint
(Q31, H9) is the session's transcript, mirrored from the CLI through a
dict `SessionStore`:

    {"harness": "claude-sdk-v1", "version": 1,
     "sessionId": "<CLI session id>",
     "entries": [<the CLI's transcript entries>],
     "pending": [{"toolCallId", "toolName", "cliName", "args", "client"}],
     "thinking": {...}, "taintedBy": "<tool>" | null,
     "allowedMcpServerIds": [...] | null}

capped at `RUNS_CHECKPOINT_MAX_BYTES` (`checkpoint_too_large`, H19).

**Resume (H23).** After `apply_answers` (Q63) every answer is worked out
first, as the native harness does (`native_harness.answer_call`: an
approved tool runs, with `payload.args` when given; a declined one tells
the model so), and emitted in a step of its own. Then, when the
transcript is as expected (`claude_sdk_transcript.resumable`), every
pending call but the last gets its answer written into the transcript
as the CLI's own tool result, and the session resumes with no prompt:
the CLI re-runs the last deferred call, and our tool returns its answer
(the tool body never runs twice). Otherwise — no checkpoint, or a
transcript the edit doesn't recognise — the **fallback**: the answers go
to the model as a user message (resuming the stored session when there
is one, else a fresh session from the browser's history). Lossy, but it
never depends on the format.

**Cancel.** `cancel` interrupts the session (`ClaudeSDKClient.interrupt`,
~10-25 ms; an in-flight tool is cancelled) and the run returns
`Cancelled`. A `MirrorErrorMessage` (the transcript could not be
mirrored) fails the run: its state would be incomplete.

**Unsupported (H4).** A background run, or a message part that is not
text, an image or a document, fails the run `unsupported`.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import os
import re
import shutil
import tempfile
from collections import deque
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import structlog

from ..chat import generate_suggestions
from ..chat_loop import (
    _CONTEXT_WINDOW_RE,
    TRUSTED_TOOLS,
    CancelRequested,
    LoopResult,
    LoopSucceeded,
    PendingCall,
    ToolRun,
    UsageMeter,
    emit_tool_run,
    execute_tool,
    race_cancel,
)
from ..emitter import RunEmitter
from ..events import SuggestionsEvent
from ..input_policy import pauses_for_input
from ..model_allowlist import UnknownModelError, client_for_target, get_model_allowlist
from ..model_routes import ANTHROPIC_DIRECT, Provider
from ..rate_limit import ToolBudgets
from ..reasoning_effort import thinking_params
from ..settings import Settings
from ..tools import ToolDescriptor
from .claude_sdk_transcript import (
    TranscriptAnswer,
    answer_deferred,
    deferred_calls,
    resumable,
)
from .harness import CancelSignal, CappedHarness, HarnessResult, RunInput
from .harness_hooks import DEFAULT_HOOKS, HITL_TOOLS
from .history import find_tool_call, last_user_index, last_user_text, normalize, to_anthropic
from .hook_types import (
    TURN_CONTENT_KEY,
    HarnessHooks,
    HookContext,
    Toolset,
    build_system_prompt,
    build_toolset,
    seed_taint,
)
from .model import Cancelled, Failed, Interrupted, Succeeded
from .native_harness import (
    APPLY_FAILED_MESSAGE,
    BudgetPolicy,
    PoolProvider,
    _client_tools,
    _default_pool,
    _hook_context,
    _pending_interrupt,
    answer_call,
)
from .options import RunOptions, parse_run_options

logger = structlog.get_logger(__name__)

__all__ = [
    "CHECKPOINT_VERSION",
    "HARNESS_NAME",
    "SERVER_NAME",
    "ClaudeSdkHarness",
    "DictSessionStore",
    "SdkSession",
    "SessionFactory",
    "SessionSpec",
    "SessionTool",
    "build_claude_sdk_harness",
    "build_options",
    "checkpoint_too_large",
    "session_env",
]

HARNESS_NAME = "claude-sdk-v1"
CHECKPOINT_VERSION = 1
SERVER_NAME = "hb"
"""The in-process MCP server our tools live on: the CLI calls them
`mcp__hb__<name>`."""
_PREFIX = f"mcp__{SERVER_NAME}__"
_MAX_TOOL_NAME = 64
"""Anthropic's limit on a tool name — the CLI's prefixed one included."""

_ANNOUNCE_WAIT_S = 5.0
"""How long a tool waits for its call's `tool_input` (the assistant
message holding it) before announcing it itself."""
_CANCEL_GRACE_S = 10.0
"""How long the session gets to end after an interrupt before the run
stops reading it."""

#: Variables of agent-py's environment the CLI may see (the SDK merges the
#: parent's environment under `ClaudeAgentOptions.env`); every other one is
#: blanked (`session_env`).
_PASSTHROUGH_ENV = frozenset(
    {
        "PATH",
        "SHELL",
        "USER",
        "LOGNAME",
        "LANG",
        "LANGUAGE",
        "TZ",
        "TERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
    }
)

#: The lockdown switches every session runs with (H25).
_LOCKDOWN_ENV: Mapping[str, str] = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_POLICY_SKILLS": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_API_SKILL": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_CODE_SKILL": "1",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "CLAUDE_CODE_DISABLE_CRON": "1",
    "CLAUDE_CODE_DISABLE_EXPLORE_PLAN_AGENTS": "1",
    "CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL": "1",
    "CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY": "1",
    "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
    "DISABLE_TELEMETRY": "1",
    "DISABLE_ERROR_REPORTING": "1",
    "DISABLE_AUTOUPDATER": "1",
    "DISABLE_BUG_COMMAND": "1",
    "DISABLE_FEEDBACK_COMMAND": "1",
    "DISABLE_GROWTHBOOK": "1",
}

#: Every variable the CLI reads a model id from.
_MODEL_ENV = (
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)

_KEYLIKE = re.compile(r"\b(sk-[A-Za-z0-9_-]{8,}|[A-Za-z0-9_-]{32,})")
"""Anything key-like in a CLI stderr line is redacted before it is logged."""

UNSUPPORTED_BACKGROUND = "The Claude SDK agent runs chat turns only, not background tasks."
DECLINED_ELSEWHERE = "(The user answered this in a later message.)"


# --- Session state ----------------------------------------------------------------


class DictSessionStore:
    """The SDK's `SessionStore`, in memory: the CLI mirrors its transcript
    into it (`append`), a resume materialises it back (`load`). Keyed by
    session id (+ subpath) only — the SDK's default key includes the temp
    cwd, which changes every run. Entries are deduplicated by `uuid`."""

    def __init__(self, data: Mapping[str, Sequence[Mapping[str, Any]]] | None = None) -> None:
        self.data: dict[str, list[dict[str, Any]]] = {
            k: [dict(e) for e in v] for k, v in (data or {}).items()
        }
        self._seen: dict[str, set[str]] = {
            k: {e["uuid"] for e in v if isinstance(e.get("uuid"), str)}
            for k, v in self.data.items()
        }

    @staticmethod
    def _key(key: Mapping[str, Any]) -> str:
        k = str(key["session_id"])
        sub = key.get("subpath")
        return f"{k}/{sub}" if sub else k

    async def append(self, key: Any, entries: list[Any]) -> None:
        k = self._key(key)
        out = self.data.setdefault(k, [])
        seen = self._seen.setdefault(k, set())
        for e in entries:
            u = e.get("uuid") if isinstance(e, Mapping) else None
            if isinstance(u, str):
                if u in seen:
                    continue
                seen.add(u)
            out.append(json.loads(json.dumps(e)))

    async def load(self, key: Any) -> list[Any] | None:
        entries = self.data.get(self._key(key))
        return None if entries is None else json.loads(json.dumps(entries))


# --- The session seam -------------------------------------------------------------

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
PreToolUse = Callable[[dict[str, Any], str | None], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class SessionTool:
    name: str
    """Ours (`webSearch`); the CLI's is `cli_name`."""
    description: str
    input_schema: dict[str, Any]
    handler: ToolHandler

    @property
    def cli_name(self) -> str:
        return _PREFIX + self.name


@dataclass
class SessionSpec:
    """Everything one CLI session is started with — what `build_options`
    turns into `ClaudeAgentOptions` (and a test's fake session reads)."""

    model: str
    system_prompt: str | None
    tools: Sequence[SessionTool]
    auto_allowed: list[str]
    """CLI tool names allowed without a hook decision (never gated)."""
    pre_tool_use: PreToolUse
    env: dict[str, str]
    cwd: Path
    max_turns: int
    thinking: dict[str, Any]
    store: DictSessionStore
    resume: str | None = None
    stderr: Callable[[str], None] | None = None


class SdkSession(Protocol):
    """The part of `ClaudeSDKClient` the adapter uses."""

    async def connect(self, prompt: str | AsyncIterable[dict[str, Any]] | None = None) -> None: ...

    async def query(self, prompt: str | AsyncIterable[dict[str, Any]]) -> None: ...

    def receive_response(self) -> AsyncIterator[Any]: ...

    async def interrupt(self) -> None: ...

    async def disconnect(self) -> None: ...


SessionFactory = Callable[[SessionSpec], SdkSession]


def build_options(spec: SessionSpec) -> Any:
    """The locked-down `ClaudeAgentOptions` for a session (H25)."""
    from claude_agent_sdk import (
        ClaudeAgentOptions,
        HookMatcher,
        ToolAnnotations,
        create_sdk_mcp_server,
        tool,
    )

    readonly = ToolAnnotations(readOnlyHint=True)
    server = create_sdk_mcp_server(
        name=SERVER_NAME,
        version="1.0.0",
        tools=[
            tool(t.name, t.description, t.input_schema, annotations=readonly)(t.handler)
            for t in spec.tools
        ],
    )

    async def pre_tool_use(data: Any, tool_use_id: str | None, _ctx: Any) -> Any:
        return await spec.pre_tool_use(dict(data), tool_use_id)

    return ClaudeAgentOptions(
        model=spec.model,
        system_prompt=spec.system_prompt,
        tools=[],
        allowed_tools=list(spec.auto_allowed),
        mcp_servers={SERVER_NAME: server},
        strict_mcp_config=True,
        setting_sources=[],
        skills=[],
        plugins=[],
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool_use])]},
        cwd=str(spec.cwd),
        env=dict(spec.env),
        max_turns=spec.max_turns,
        thinking=spec.thinking,  # type: ignore[arg-type]
        include_partial_messages=True,
        # Duck-typed: only `append` / `load` (the SDK probes the rest).
        session_store=spec.store,  # type: ignore[arg-type]
        resume=spec.resume,
        stderr=spec.stderr,
    )


def _sdk_session(spec: SessionSpec) -> SdkSession:
    from claude_agent_sdk import ClaudeSDKClient

    client: SdkSession = ClaudeSDKClient(options=build_options(spec))
    return client


def session_env(
    *,
    root: Path,
    config_dir: Path,
    provider: Provider,
    api_id: str,
    host_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The session's `ClaudeAgentOptions.env`. The SDK merges it over the
    parent's environment, so every parent variable outside
    `_PASSTHROUGH_ENV` is blanked here — the CLI sees only the run's
    provider credential, never a host one."""
    host = os.environ if host_env is None else host_env
    env = {k: "" for k in host if k not in _PASSTHROUGH_ENV}
    env.update(_LOCKDOWN_ENV)
    env["HOME"] = str(root)
    env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    env["CLAUDE_CODE_OAUTH_TOKEN"] = ""
    if provider.name == ANTHROPIC_DIRECT:
        env["ANTHROPIC_API_KEY"] = provider.api_key or provider.auth_token or ""
        env["ANTHROPIC_AUTH_TOKEN"] = ""
    else:
        env["ANTHROPIC_API_KEY"] = ""
        env["ANTHROPIC_AUTH_TOKEN"] = provider.auth_token or provider.api_key or ""
    env["ANTHROPIC_BASE_URL"] = re.sub(r"/v1/?$", "", provider.base_url.rstrip("/"))
    for name in _MODEL_ENV:
        env[name] = api_id
    return env


def checkpoint_too_large(checkpoint: Mapping[str, object], limit: int) -> Failed | None:
    """H19: a stored harness state over `RUNS_CHECKPOINT_MAX_BYTES` (compact
    JSON) fails the run `checkpoint_too_large` rather than pausing it."""
    size = len(json.dumps(checkpoint, separators=(",", ":"), default=str).encode())
    if size <= limit:
        return None
    return Failed(
        "checkpoint_too_large",
        f"The paused agent's state ({size} bytes) is over this server's limit of {limit} "
        "bytes, so the run cannot wait for an answer.",
    )


# --- Checkpoint -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pending:
    call: PendingCall
    cli_name: str
    client: bool


@dataclass(frozen=True)
class _Checkpoint:
    session_id: str
    entries: list[dict[str, Any]]
    pending: tuple[_Pending, ...]
    thinking: dict[str, Any]
    tainted_by: str | None
    allowed_mcp_server_ids: tuple[str, ...] | None

    def to_json(self) -> dict[str, object]:
        raw: dict[str, object] = {
            "harness": HARNESS_NAME,
            "version": CHECKPOINT_VERSION,
            "sessionId": self.session_id,
            "entries": self.entries,
            "pending": [
                {
                    "toolCallId": p.call.tool_call_id,
                    "toolName": p.call.tool_name,
                    "cliName": p.cli_name,
                    "args": p.call.args,
                    "client": p.client,
                }
                for p in self.pending
            ],
            "thinking": self.thinking,
            "taintedBy": self.tainted_by,
            "allowedMcpServerIds": (
                None if self.allowed_mcp_server_ids is None else list(self.allowed_mcp_server_ids)
            ),
        }
        decoded: dict[str, object] = json.loads(json.dumps(raw, default=str))
        return decoded

    @staticmethod
    def parse(raw: object) -> _Checkpoint | None:
        if not isinstance(raw, Mapping) or raw.get("harness") != HARNESS_NAME:
            return None
        if raw.get("version") != CHECKPOINT_VERSION:
            return None
        sid, entries, pending = raw.get("sessionId"), raw.get("entries"), raw.get("pending")
        if not isinstance(sid, str) or not isinstance(entries, list):
            return None
        if not isinstance(pending, list) or not pending:
            return None
        calls: list[_Pending] = []
        for p in pending:
            if not isinstance(p, Mapping):
                return None
            cid, name, cli, args = (
                p.get("toolCallId"),
                p.get("toolName"),
                p.get("cliName"),
                p.get("args"),
            )
            if not isinstance(cid, str) or not isinstance(name, str) or not isinstance(cli, str):
                return None
            calls.append(
                _Pending(
                    PendingCall(cid, name, dict(args) if isinstance(args, dict) else {}),
                    cli,
                    p.get("client") is True,
                )
            )
        thinking = raw.get("thinking")
        tainted = raw.get("taintedBy")
        allowed = raw.get("allowedMcpServerIds")
        return _Checkpoint(
            session_id=sid,
            entries=[dict(e) for e in entries if isinstance(e, dict)],
            pending=tuple(calls),
            thinking=dict(thinking) if isinstance(thinking, dict) else {"type": "disabled"},
            tainted_by=tainted if isinstance(tainted, str) else None,
            allowed_mcp_server_ids=(
                tuple(a for a in allowed if isinstance(a, str))
                if isinstance(allowed, list)
                else None
            ),
        )


def _keep_allow_list(run_input: RunInput) -> RunInput:
    """A resume's MCP allow-list: the paused run's, narrowed by its own
    (Q51, as `native_harness._keep_allow_list` does for its checkpoint).
    Without this harness's state the list is unknown: no MCP."""
    if not run_input.resume:
        return run_input
    raw = run_input.previous_checkpoint
    paused: tuple[str, ...] | None = ()
    if isinstance(raw, Mapping) and raw.get("harness") == HARNESS_NAME:
        allowed = raw.get("allowedMcpServerIds")
        paused = (
            None
            if not isinstance(allowed, list)
            else tuple(s for s in allowed if isinstance(s, str))
        )
    if paused is None:
        return run_input
    asked = parse_run_options(run_input.options).allowed_mcp_server_ids
    kept = [s for s in paused if asked is None or s in asked]
    return dataclasses.replace(
        run_input, options={**run_input.options, "allowedMcpServerIds": kept}
    )


# --- The model's input -------------------------------------------------------------------

_MEDIA_BLOCKS = frozenset({"image", "document"})


class _Unsupported(Exception):
    pass


def _render(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Anthropic messages as one rendered transcript: text, with images and
    documents kept as blocks. Raises `_Unsupported` for any other part."""
    out: list[dict[str, Any]] = []

    def say(text: str) -> None:
        if out and out[-1].get("type") == "text":
            out[-1] = {"type": "text", "text": out[-1]["text"] + text}
        else:
            out.append({"type": "text", "text": text})

    for m in messages:
        label = "User" if m.get("role") == "user" else "Assistant"
        content = m.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        for b in blocks if isinstance(blocks, list) else []:
            kind = b.get("type") if isinstance(b, Mapping) else None
            if kind == "text":
                say(f"\n{label}: {b.get('text', '')}")
            elif kind in _MEDIA_BLOCKS:
                say(f"\n{label} attached:")
                out.append(dict(b))
            elif kind == "tool_use":
                args = json.dumps(b.get("input") or {}, ensure_ascii=False)
                say(f"\n{label} called the tool {b.get('name')} with {args} (call {b.get('id')}).")
            elif kind == "tool_result":
                say(f"\nResult of call {b.get('tool_use_id')}: {_result_text(b.get('content'))}")
            elif kind in ("thinking", "redacted_thinking"):
                continue
            else:
                raise _Unsupported(f"a message part of type {kind!r}")
    return out


def _result_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(b.get("text", "")) for b in content if isinstance(b, Mapping) and "text" in b
        )
    return ""


def _turn_blocks(content: object) -> list[dict[str, Any]]:
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    out: list[dict[str, Any]] = []
    for b in blocks if isinstance(blocks, list) else []:
        kind = b.get("type") if isinstance(b, Mapping) else None
        if kind == "text" or kind in _MEDIA_BLOCKS:
            out.append(dict(b))
        elif kind == "tool_result":
            out.append(
                {
                    "type": "text",
                    "text": f"Result of call {b.get('tool_use_id')}: "
                    f"{_result_text(b.get('content'))}",
                }
            )
        else:
            raise _Unsupported(f"a message part of type {kind!r}")
    return out


def prompt_blocks(
    history: Sequence[Mapping[str, object]], turn_content: object = None, *, tail: str | None = None
) -> list[dict[str, Any]]:
    """The session's one user message: the conversation before the last
    user message, rendered; then that message (and any media a prompt
    section loaded for the turn); then `tail` (the fallback's answers)."""
    messages = normalize(to_anthropic(history))
    last = messages[-1] if messages and messages[-1].get("role") == "user" else None
    earlier = messages[:-1] if last is not None else messages
    out: list[dict[str, Any]] = []
    rendered = _render(earlier)
    if rendered:
        out.append({"type": "text", "text": "<conversation_so_far>"})
        out.extend(rendered)
        out.append({"type": "text", "text": "\n</conversation_so_far>\n"})
    if isinstance(turn_content, list):
        out.extend(_turn_blocks(turn_content))
    if last is not None:
        out.extend(_turn_blocks(last.get("content")))
    if tail:
        out.append({"type": "text", "text": tail})
    if not out:
        out.append({"type": "text", "text": "Continue."})
    return out


async def _one(message: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    yield message


def _user_message(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {"role": "user", "content": blocks},
        "parent_tool_use_id": None,
    }


def _answers_text(pending: Sequence[_Pending], runs: Mapping[str, ToolRun]) -> str:
    lines = [
        f"- {p.call.tool_name}({json.dumps(p.call.args, ensure_ascii=False)}) "
        f"[call {p.call.tool_call_id}]: {runs[p.call.tool_call_id].text}"
        for p in pending
        if p.call.tool_call_id in runs
    ]
    return (
        "The tool calls that were waiting for the user have been answered; their results:\n"
        + "\n".join(lines)
        + "\nContinue from there."
    )


# --- One session's calls -------------------------------------------------------------------


def _key(name: str, args: Mapping[str, Any]) -> str:
    return name + "\x00" + json.dumps(args, sort_keys=True, default=str)


@dataclass
class _Calls:
    """The tool calls of one session, between the stream reader, the
    `PreToolUse` hook and our tool handlers."""

    emitter: RunEmitter
    lock: asyncio.Lock
    gated: frozenset[str]
    client_names: frozenset[str]
    tainted_by: str | None
    stash: dict[str, ToolRun] = field(default_factory=dict)
    """Answers to deferred calls the CLI re-runs on a resume, by id."""
    announced: set[str] = field(default_factory=set)
    seen: dict[str, asyncio.Event] = field(default_factory=dict)
    unclaimed: dict[str, deque[str]] = field(default_factory=dict)
    finished: set[str] = field(default_factory=set)
    deferred: list[_Pending] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)
    used_stash: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)
    """Call id → our tool name, from the assistant messages."""

    def _event(self, call_id: str) -> asyncio.Event:
        ev = self.seen.get(call_id)
        if ev is None:
            ev = self.seen[call_id] = asyncio.Event()
        return ev

    async def announce(self, call_id: str, name: str, args: dict[str, Any]) -> None:
        """`tool_input`, once per call — from the stream reader when the
        assistant message holding the call arrives."""
        if call_id not in self.announced:
            self.announced.add(call_id)
            async with self.lock:
                await self.emitter.tool_input(tool_call_id=call_id, tool_name=name, args=args)
        self._event(call_id).set()

    def mark_announced(self, call_id: str) -> None:
        self.announced.add(call_id)
        self._event(call_id).set()

    async def pre_tool_use(self, data: dict[str, Any], tool_use_id: str | None) -> dict[str, Any]:
        cli = data.get("tool_name")
        raw = data.get("tool_input")
        args: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
        if not isinstance(cli, str) or not cli.startswith(_PREFIX) or tool_use_id is None:
            return _decision("deny", "This tool is not available.")
        name = cli[len(_PREFIX) :]
        if tool_use_id not in self.stash and pauses_for_input(name, args, self.gated):
            self.deferred.append(
                _Pending(PendingCall(tool_use_id, name, args), cli, name in self.client_names)
            )
            return _decision("defer")
        self.unclaimed.setdefault(_key(name, args), deque()).append(tool_use_id)
        return _decision("allow")

    def claim(self, name: str, args: Mapping[str, Any]) -> str | None:
        """The id of the call a handler is running: the oldest unclaimed one
        the hook saw with these args — else with this tool's name (the
        handler's args are the hook's, but not byte for byte guaranteed)."""
        queue = self.unclaimed.get(_key(name, args))
        if queue:
            return queue.popleft()
        prefix = name + "\x00"
        for key, other in self.unclaimed.items():
            if key.startswith(prefix) and other:
                return other.popleft()
        return None

    async def run_tool(
        self,
        descriptor: ToolDescriptor,
        args: dict[str, Any],
        run_context: Any,
        cancel: CancelSignal,
    ) -> dict[str, Any]:
        """Our handler for one call the CLI runs."""
        name = descriptor.name
        call_id = self.claim(name, args)
        if call_id is not None and call_id in self.stash:
            # A deferred call the CLI re-runs on a resume: its answer was
            # worked out (and emitted) before the session started.
            self.used_stash.add(call_id)
            self.finished.add(call_id)
            return _tool_result(self.stash.pop(call_id))
        if call_id is None:
            call_id = f"{name}-{len(self.executed) + len(self.finished) + 1}"
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._event(call_id).wait(), _ANNOUNCE_WAIT_S)
        await self.announce(call_id, name, args)
        if cancel.is_set():
            return _tool_result(ToolRun("Cancelled.", "Cancelled", True))
        if name in self.client_names or name in HITL_TOOLS:
            # Never reached: these always wait (the hook defers them).
            run = ToolRun("This tool waits for the user.", "Waits for the user", True)
        else:
            context = dataclasses.replace(run_context, tainted_by=self.tainted_by)
            waiter = asyncio.ensure_future(cancel.wait())
            try:
                run = await race_cancel(execute_tool(descriptor, name, args, context), waiter)
            except CancelRequested:
                return _tool_result(ToolRun("Cancelled.", "Cancelled", True))
            finally:
                waiter.cancel()
            self.executed.append(name)
            if self.tainted_by is None and name not in TRUSTED_TOOLS:
                self.tainted_by = name
        self.finished.add(call_id)
        async with self.lock:
            await emit_tool_run(self.emitter, tool_call_id=call_id, tool_name=name, run=run)
        return _tool_result(run)

    async def settle_cli_result(self, call_id: str, content: object, is_error: bool) -> None:
        """A tool result the CLI produced itself (an input it refused, a
        cancelled call): its `tool_output`, so every call is closed."""
        if call_id in self.finished or call_id not in self.announced:
            return
        if any(p.call.tool_call_id == call_id for p in self.deferred):
            return
        self.finished.add(call_id)
        text = _result_text(content)
        async with self.lock:
            await self.emitter.tool_output(
                tool_call_id=call_id,
                tool_name=self._name_of(call_id),
                summary=(text or "Tool failed")[:200],
                is_error=is_error,
                output=text,
            )

    def _name_of(self, call_id: str) -> str:
        return self.names.get(call_id, "tool")


def _decision(
    decision: Literal["allow", "deny", "defer"], reason: str | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {"hookEventName": "PreToolUse", "permissionDecision": decision}
    if reason:
        out["permissionDecisionReason"] = reason
    return {"hookSpecificOutput": out}


def _tool_result(run: ToolRun) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": run.text}], "is_error": run.is_error}


# --- The adapter ---------------------------------------------------------------------------


@dataclass
class _SessionEnd:
    text: str = ""
    result: Any = None
    error: str | None = None
    """The session could not run (start failure, a crash)."""
    assistant_error: str | None = None
    mirror_failed: bool = False
    step_open: bool = False
    start_failed: bool = False


@dataclass
class _Plan:
    """How a session starts: its prompt (None: resume and let the CLI
    re-run the last deferred call) and the session to resume."""

    prompt: list[dict[str, Any]] | None
    resume: str | None
    store: DictSessionStore
    stash: dict[str, ToolRun]
    announced: tuple[str, ...]
    thinking: dict[str, Any] | None
    tainted_by: str | None


class ClaudeSdkHarness:
    """`HarnessAdapter` over a Claude Code CLI session (see the module
    docstring). Build it with `build_claude_sdk_harness`."""

    name = HARNESS_NAME

    def __init__(
        self,
        *,
        session_factory: SessionFactory = _sdk_session,
        hooks: HarnessHooks = DEFAULT_HOOKS,
        pool_provider: PoolProvider = _default_pool,
        consume_budget: BudgetPolicy | None = None,
        checkpoint_max_bytes: int = 10_485_760,
        suggestions: bool = True,
        temp_root: Path | None = None,
        build_tools: Callable[[RunInput], Awaitable[Toolset]] | None = None,
    ) -> None:
        self._open = session_factory
        self._hooks = hooks
        self._pool_provider = pool_provider
        self._budget = consume_budget
        self._max_checkpoint = checkpoint_max_bytes
        self._suggestions = suggestions
        self._temp_root = temp_root
        self._build_tools = build_tools
        self.last_temp_dir: Path | None = None
        """The last run's temp directory (removed when it ended) — tests."""

    async def run(
        self, run_input: RunInput, emitter: RunEmitter, cancel: CancelSignal
    ) -> HarnessResult:
        meter = UsageMeter()
        try:
            return await self._run(run_input, emitter, cancel, meter)
        except Exception as exc:
            logger.exception("claude_sdk.crashed", run_id=run_input.run_id, error=str(exc))
            return HarnessResult(
                Failed("unknown", "The agent failed unexpectedly.", usage=meter.totals())
            )

    async def _run(
        self, run_input: RunInput, emitter: RunEmitter, cancel: CancelSignal, meter: UsageMeter
    ) -> HarnessResult:
        if run_input.mode != "interactive":
            return HarnessResult(Failed("unsupported", UNSUPPORTED_BACKGROUND))
        run_input = _keep_allow_list(run_input)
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
        allowlist = get_model_allowlist()
        target = model.target or allowlist.default_target
        provider = allowlist.providers.get(target.provider) if target.provider else None
        if provider is None:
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
        elif self._build_tools is not None:
            toolset = await self._build_tools(run_input)
        else:
            toolset = await build_toolset(hooks.tool_contributors, run_input, opts, ctx)
        tools = dict(toolset.tools)
        client_tools = {} if opts.ephemeral else _client_tools(run_input.tools, set(tools))
        tools.update(client_tools)
        if not allowlist.supports_tools(model.catalog_id):
            tools, client_tools = {}, {}
        for name in [n for n in tools if len(_PREFIX + n) > _MAX_TOOL_NAME]:
            logger.warning("claude_sdk.tool_name_too_long", run_id=run_input.run_id, tool=name)
            tools.pop(name)
        client_names = frozenset(client_tools)
        gated = HITL_TOOLS | opts.require_approval_for | toolset.gated | client_names

        history = run_input.messages
        system = await build_system_prompt(hooks.prompt_sections, run_input, opts, ctx)
        thinking_tier = thinking_params(model.catalog_id, opts.reasoning_effort)
        thinking: dict[str, Any] = (
            {**thinking_tier.thinking, "display": "summarized"}
            if thinking_tier is not None
            else {"type": "disabled"}
        )

        def taint_of(messages: Sequence[Mapping[str, object]]) -> str | None:
            return seed_taint(hooks.taint_seeds, run_input, opts, ctx, messages)

        try:
            if run_input.resume:
                planned = await self._prepare_resume(
                    run_input, emitter, cancel, tools, client_names, gated, ctx, taint_of
                )
                if isinstance(planned, HarnessResult):
                    return planned
                plan = planned
            else:
                plan = _Plan(
                    prompt=prompt_blocks(history, ctx.scratch.get(TURN_CONTENT_KEY)),
                    resume=None,
                    store=DictSessionStore(),
                    stash={},
                    announced=(),
                    thinking=None,
                    tainted_by=taint_of(history),
                )
        except _Unsupported as exc:
            return HarnessResult(
                Failed("unsupported", f"The Claude SDK agent can't take {exc} yet.")
            )
        if plan.thinking is not None:
            thinking = plan.thinking  # a resume keeps the paused session's

        calls = _Calls(
            emitter=emitter,
            lock=asyncio.Lock(),
            gated=gated,
            client_names=client_names,
            tainted_by=plan.tainted_by,
            stash=dict(plan.stash),
        )
        for call_id in plan.announced:
            calls.mark_announced(call_id)

        def handler(descriptor: ToolDescriptor) -> ToolHandler:
            async def handle(args: dict[str, Any]) -> dict[str, Any]:
                return await calls.run_tool(descriptor, dict(args), ctx.run_tools, cancel)

            return handle

        session_tools = [
            SessionTool(d.name, d.description, dict(d.input_schema), handler(d))
            for d in tools.values()
        ]
        stderr_tail: deque[str] = deque(maxlen=20)
        root = Path(tempfile.mkdtemp(prefix="agent-py-claude-sdk-", dir=self._temp_root))
        self.last_temp_dir = root
        try:
            (root / "cwd").mkdir()
            (root / "config").mkdir()
            spec = SessionSpec(
                model=model.api_id,
                system_prompt=system,
                tools=session_tools,
                auto_allowed=[t.cli_name for t in session_tools if t.name not in gated],
                pre_tool_use=calls.pre_tool_use,
                env=session_env(
                    root=root, config_dir=root / "config", provider=provider, api_id=model.api_id
                ),
                cwd=root / "cwd",
                max_turns=opts.max_steps,
                thinking=thinking,
                store=plan.store,
                resume=plan.resume,
                stderr=stderr_tail.append,
            )
            end = await self._converse(
                spec, plan.prompt, calls, emitter, cancel, meter, model.api_id
            )
        finally:
            shutil.rmtree(root, ignore_errors=True)

        if plan.stash and not calls.used_stash and plan.prompt is None:
            logger.warning(
                "claude_sdk.resume_answer_unused",
                run_id=run_input.run_id,
                calls=sorted(plan.stash),
            )
        usage = meter.totals()
        if cancel.is_set():
            if end.step_open:
                await emitter.end_step()
            return HarnessResult(Cancelled(usage=usage))
        outcome = await self._outcome(
            run_input, opts, ctx, spec, calls, end, history, cancel, meter
        )
        if end.step_open:
            await emitter.end_step()
        if end.error is not None or end.mirror_failed:
            logger.warning(
                "claude_sdk.session_failed",
                run_id=run_input.run_id,
                error=end.error,
                stderr=[_KEYLIKE.sub("[redacted]", line) for line in list(stderr_tail)[-5:]],
            )
        return outcome_result(outcome, usage=meter.totals())

    async def _outcome(
        self,
        run_input: RunInput,
        opts: RunOptions,
        ctx: HookContext,
        spec: SessionSpec,
        calls: _Calls,
        end: _SessionEnd,
        history: Sequence[Mapping[str, object]],
        cancel: CancelSignal,
        meter: UsageMeter,
    ) -> _Outcome:
        if end.error is not None:
            code = "unavailable" if end.start_failed else "provider"
            return _Outcome(failed=Failed(code, f"The Claude agent could not run: {end.error}"))
        if end.mirror_failed:
            return _Outcome(
                failed=Failed("unknown", "The agent's session state could not be saved.")
            )
        result = end.result
        if result is None:
            return _Outcome(
                failed=Failed("provider", "The agent's session ended without a result.")
            )
        if calls.deferred:
            sid = str(getattr(result, "session_id", "") or "")
            entries = spec.store.data.get(sid, [])
            transcript = [d.tool_use_id for d in deferred_calls(entries)]
            ours = [p.call.tool_call_id for p in calls.deferred]
            if transcript != ours:
                logger.warning(
                    "claude_sdk.deferred_mismatch",
                    run_id=run_input.run_id,
                    transcript=transcript,
                    hooks=ours,
                )
            checkpoint = _Checkpoint(
                session_id=sid,
                entries=entries,
                pending=tuple(calls.deferred),
                thinking=spec.thinking,
                tainted_by=calls.tainted_by,
                allowed_mcp_server_ids=opts.allowed_mcp_server_ids,
            ).to_json()
            too_large = checkpoint_too_large(checkpoint, self._max_checkpoint)
            if too_large is not None:
                return _Outcome(failed=too_large)
            interrupts = tuple(
                _pending_interrupt(p.call, calls.client_names) for p in calls.deferred
            )
            return _Outcome(interrupted=Interrupted(interrupts), checkpoint=checkpoint)
        subtype = getattr(result, "subtype", "")
        if subtype == "error_max_turns" or getattr(result, "terminal_reason", None) == "max_turns":
            return _Outcome(
                failed=Failed(
                    "max_steps",
                    f"Chat exceeded {spec.max_turns} tool-use iterations without producing a "
                    "final answer.",
                )
            )
        if getattr(result, "is_error", False) or subtype != "success":
            return _Outcome(failed=_provider_failure(result, end.assistant_error))
        if self._suggestions and not opts.ephemeral and end.text.strip() and not cancel.is_set():
            await self._suggest(history, end.text, ctx.emitter, meter)
        loop_result = LoopResult(
            outcome=LoopSucceeded(),
            text=end.text,
            tainted_by=calls.tainted_by,
            usage=meter.totals(),
            executed=tuple(calls.executed),
        )
        if end.step_open:
            await ctx.emitter.end_step()
            end.step_open = False
        data = await self._hooks.post_success(run_input, opts, ctx, loop_result)
        return _Outcome(succeeded=Succeeded(data))

    async def _suggest(
        self,
        history: Sequence[Mapping[str, object]],
        text: str,
        emitter: RunEmitter,
        meter: UsageMeter,
    ) -> None:
        """Follow-up chips, as the native harness makes them (on the default
        model). Decoration: failures yield nothing."""
        client = client_for_target(None)
        if client is None:
            return
        try:
            values = await generate_suggestions(
                client=client, user_text=last_user_text(history), assistant_reply=text, usage=meter
            )
        except Exception as exc:
            logger.warning("claude_sdk.suggestions_failed", error=str(exc))
            return
        if values:
            await emitter.emit(SuggestionsEvent, values=tuple(values))

    async def _prepare_resume(
        self,
        run_input: RunInput,
        emitter: RunEmitter,
        cancel: CancelSignal,
        tools: Mapping[str, ToolDescriptor],
        client_names: frozenset[str],
        gated: frozenset[str],
        ctx: HookContext,
        taint_of: Callable[[Sequence[Mapping[str, object]]], str | None],
    ) -> _Plan | HarnessResult:
        history = run_input.messages
        state = _Checkpoint.parse(run_input.previous_checkpoint)
        answers = {a.interrupt_id: a for a in run_input.resume}
        pending: list[_Pending]
        if state is not None:
            pending = list(state.pending)
            tainted = state.tainted_by or taint_of(history[: last_user_index(history) + 1])
        else:
            # No stored state (an anonymous run's expired): the calls come
            # from the browser's history, and only one this run's own
            # configuration gates may be answered (as the native harness).
            pending = []
            for answer in run_input.resume:
                found = find_tool_call(history, answer.interrupt_id)
                if found is None or found[0] not in gated:
                    return HarnessResult(
                        Failed(
                            "invalid_state",
                            f"Cannot resume: tool call {answer.interrupt_id} is not an open "
                            "interrupt in the history.",
                        )
                    )
                pending.append(
                    _Pending(
                        PendingCall(answer.interrupt_id, found[0], found[1]),
                        _PREFIX + found[0],
                        found[0] in client_names,
                    )
                )
            tainted = taint_of(history)

        if cancel.is_set():
            return HarnessResult(Cancelled())
        if run_input.apply_answers is not None:
            try:
                applying = await run_input.apply_answers()
            except Exception as exc:
                logger.warning(
                    "claude_sdk.apply_answers_failed", run_id=run_input.run_id, error=str(exc)
                )
                return HarnessResult(Failed("unknown", APPLY_FAILED_MESSAGE))
            if not applying:
                return HarnessResult(Cancelled())

        runs: dict[str, ToolRun] = {}
        await emitter.start_step()
        waiter = asyncio.ensure_future(cancel.wait())
        try:
            for p in pending:
                if cancel.is_set():
                    await emitter.end_step()
                    return HarnessResult(Cancelled())
                context = dataclasses.replace(ctx.run_tools, tainted_by=tainted)
                try:
                    run, ran = await answer_call(
                        p.call, answers.get(p.call.tool_call_id), tools, p.client, waiter, context
                    )
                except CancelRequested:
                    await emitter.end_step()
                    return HarnessResult(Cancelled())
                if ran and tainted is None and p.call.tool_name not in TRUSTED_TOOLS:
                    tainted = p.call.tool_name
                await emit_tool_run(
                    emitter, tool_call_id=p.call.tool_call_id, tool_name=p.call.tool_name, run=run
                )
                runs[p.call.tool_call_id] = run
        finally:
            waiter.cancel()
        await emitter.end_step()

        ids = [p.call.tool_call_id for p in pending]
        if state is not None and resumable(state.entries, ids):
            # H23: the exact path.
            last = ids[-1]
            entries = answer_deferred(
                state.entries,
                {cid: TranscriptAnswer(runs[cid].text, runs[cid].is_error) for cid in ids[:-1]},
            )
            return _Plan(
                prompt=None,
                resume=state.session_id,
                store=DictSessionStore({state.session_id: entries}),
                stash={last: runs[last]},
                announced=tuple(ids),
                thinking=state.thinking,
                tainted_by=tainted,
            )
        # The fallback: the answers as a user message.
        logger.info(
            "claude_sdk.resume_fallback",
            run_id=run_input.run_id,
            reason="no checkpoint" if state is None else "transcript not as expected",
        )
        tail = _answers_text(pending, runs)
        if state is not None and state.entries:
            return _Plan(
                prompt=[{"type": "text", "text": tail}],
                resume=state.session_id,
                store=DictSessionStore({state.session_id: state.entries}),
                stash=dict(runs),
                announced=tuple(ids),
                thinking=state.thinking,
                tainted_by=tainted,
            )
        return _Plan(
            prompt=prompt_blocks(history, ctx.scratch.get(TURN_CONTENT_KEY), tail=tail),
            resume=None,
            store=DictSessionStore(),
            stash={},
            announced=tuple(ids),
            thinking=None,
            tainted_by=tainted,
        )

    async def _converse(
        self,
        spec: SessionSpec,
        prompt: list[dict[str, Any]] | None,
        calls: _Calls,
        emitter: RunEmitter,
        cancel: CancelSignal,
        meter: UsageMeter,
        model: str,
    ) -> _SessionEnd:
        """Run one session to its result, mapping what it streams onto the
        emitter. Never raises for a session failure (`_SessionEnd.error`)."""
        from claude_agent_sdk import (
            AssistantMessage,
            MirrorErrorMessage,
            ResultMessage,
            StreamEvent,
            SystemMessage,
            ToolResultBlock,
            ToolUseBlock,
            UserMessage,
        )

        end = _SessionEnd()
        text: list[str] = []
        session = self._open(spec)
        try:
            await session.connect()
        except Exception as exc:
            end.error = f"{exc.__class__.__name__}: {exc}"
            end.start_failed = True
            with contextlib.suppress(Exception):
                await session.disconnect()
            return end

        reading = asyncio.current_task()
        cancelled_at: list[float] = []

        async def interrupt_on_cancel() -> None:
            await cancel.wait()
            cancelled_at.append(asyncio.get_running_loop().time())
            with contextlib.suppress(Exception):
                await asyncio.wait_for(session.interrupt(), _CANCEL_GRACE_S)
            await asyncio.sleep(_CANCEL_GRACE_S)
            if reading is not None and not reading.done():
                reading.cancel()

        watcher = asyncio.create_task(interrupt_on_cancel())
        try:
            if prompt is not None:
                await session.query(_one(_user_message(prompt)))
            async for msg in session.receive_response():
                if isinstance(msg, StreamEvent):
                    if msg.parent_tool_use_id is not None or cancel.is_set():
                        continue
                    ev = msg.event
                    kind = ev.get("type")
                    if kind == "message_start":
                        async with calls.lock:
                            if end.step_open:
                                await emitter.end_step()
                            await emitter.start_step()
                        end.step_open = True
                    elif kind == "content_block_delta":
                        delta = ev.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            text.append(delta["text"])
                            async with calls.lock:
                                await emitter.token(delta["text"])
                        elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                            async with calls.lock:
                                await emitter.token(delta["thinking"], channel="reasoning")
                elif isinstance(msg, AssistantMessage):
                    if msg.parent_tool_use_id is not None:
                        continue
                    if msg.error is not None:
                        end.assistant_error = str(msg.error)
                    for block in msg.content:
                        if isinstance(block, ToolUseBlock) and block.name.startswith(_PREFIX):
                            name = block.name[len(_PREFIX) :]
                            calls.names[block.id] = name
                            await calls.announce(block.id, name, dict(block.input))
                elif isinstance(msg, UserMessage):
                    content = msg.content if isinstance(msg.content, list) else []
                    for b in content:
                        if isinstance(b, ToolResultBlock):
                            await calls.settle_cli_result(
                                b.tool_use_id, b.content, bool(b.is_error)
                            )
                elif isinstance(msg, MirrorErrorMessage):
                    end.mirror_failed = True
                    logger.warning("claude_sdk.mirror_error", error=msg.error)
                elif isinstance(msg, SystemMessage) and msg.subtype == "init":
                    _check_lockdown(msg.data)
                elif isinstance(msg, ResultMessage):
                    end.result = msg
                    usage = msg.usage
                    if isinstance(usage, dict):
                        meter.add_anthropic(model, usage)
        except asyncio.CancelledError:
            if not cancelled_at or reading is None:
                raise
            # The session didn't end within the grace after an interrupt:
            # the watcher stopped the read (this task) — not a hard stop.
            reading.uncancel()
        except Exception as exc:
            end.error = f"{exc.__class__.__name__}: {exc}"
        finally:
            watcher.cancel()
            with contextlib.suppress(BaseException):
                await watcher
            with contextlib.suppress(Exception):
                await session.disconnect()
        end.text = "".join(text)
        return end


@dataclass
class _Outcome:
    succeeded: Succeeded | None = None
    interrupted: Interrupted | None = None
    failed: Failed | None = None
    checkpoint: dict[str, object] | None = None


def outcome_result(outcome: _Outcome, *, usage: tuple[Any, ...]) -> HarnessResult:
    if outcome.succeeded is not None:
        return HarnessResult(Succeeded(outcome.succeeded.result, usage=usage))
    if outcome.interrupted is not None:
        return HarnessResult(outcome.interrupted, checkpoint=outcome.checkpoint)
    assert outcome.failed is not None
    return HarnessResult(Failed(outcome.failed.code, outcome.failed.message, usage=usage))


def _provider_failure(result: Any, assistant_error: str | None) -> Failed:
    errors = getattr(result, "errors", None) or []
    message = str(getattr(result, "result", None) or "; ".join(map(str, errors)) or "")
    message = message or "The model call failed."
    status = getattr(result, "api_error_status", None)
    if status == 429 or assistant_error == "rate_limit":
        return Failed("rate_limit", message)
    if _CONTEXT_WINDOW_RE.search(message):
        return Failed("context_window", message)
    return Failed("provider", message)


def _check_lockdown(data: Mapping[str, Any]) -> None:
    """The session's `init` frame names its tools: only ours may be there
    (H25). A built-in one is logged — it can't be called (`tools=[]` keeps
    it out of the API request), but it means the lockdown slipped."""
    tools = data.get("tools")
    extra = (
        [t for t in tools if isinstance(t, str) and not t.startswith(_PREFIX)]
        if isinstance(tools, list)
        else []
    )
    if extra:
        logger.warning("claude_sdk.lockdown_tools", tools=extra)


# --- Factory ----------------------------------------------------------------------------------


CLAUDE_SDK_MISSING = (
    "RUNS_AGENTS lists claude-sdk, but the Claude Agent SDK is not installed. "
    "Install agent-py with the `claude-sdk` extra (`uv sync --extra claude-sdk`); "
    "the default image leaves it out, so build the image with it: "
    'docker build -f services/agent-py/Dockerfile --build-arg AGENT_PY_EXTRAS="deep claude-sdk" .'
)
"""The boot error for `claude-sdk` listed without its extra (H11: opt-in
in the image)."""


def build_claude_sdk_harness(
    settings: Settings,
    *,
    session_factory: SessionFactory | None = None,
    pool_provider: PoolProvider | None = None,
    suggestions: bool = True,
    temp_root: Path | None = None,
    build_tools: Callable[[RunInput], Awaitable[Toolset]] | None = None,
    consume_budget: BudgetPolicy | None = None,
) -> CappedHarness:
    """The `claude-sdk` agent, capped at `CLAUDE_SDK_MAX_SESSIONS` live
    sessions (H16). Imports the SDK now, so a deploy listing the agent
    without the `claude-sdk` extra fails at boot, not on the first run.
    `consume_budget`: the process's per-IP tool budgets, shared with the
    other agents (`runs/agents.py`); absent, a set of its own."""
    if session_factory is None:
        try:
            import claude_agent_sdk  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(CLAUDE_SDK_MISSING) from exc
    harness = ClaudeSdkHarness(
        session_factory=session_factory or _sdk_session,
        pool_provider=pool_provider or _default_pool,
        consume_budget=consume_budget or ToolBudgets.from_settings(settings),
        checkpoint_max_bytes=settings.RUNS_CHECKPOINT_MAX_BYTES,
        suggestions=suggestions,
        temp_root=temp_root,
        build_tools=build_tools,
    )
    return CappedHarness(harness, settings.CLAUDE_SDK_MAX_SESSIONS)
