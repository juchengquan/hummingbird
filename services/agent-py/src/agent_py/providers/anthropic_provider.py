"""Anthropic streaming step-fn factory.

Mirror of `makeStreamTextStep` in `lib/server/agent/runner.ts`. Phase
2b-1 shipped text-only streaming; Phase 2b-2 adds tool support:

  - The step lists tool descriptors when calling `messages.stream`.
  - Text deltas stream through a coalescer (~96 chars per flush) into
    the emitter, same as Phase 2b-1.
  - After the stream ends, we walk `final_message().content` for
    `tool_use` blocks. For each one we emit `tool_input`, run the
    tool, emit `tool_output`, and append the result message to the
    closed-over `messages` list so the next step sees it.
  - The step returns `done=True` when `stop_reason == 'end_turn'`
    (the model produced a final answer) and `done=False` on
    `'tool_use'` (we ran tools, model needs another turn). The
    runner's existing loop handles the iteration.

The factory takes an `AsyncClient` protocol so tests can swap a fake
that yields canned events without hitting the network. The default
`AsyncAnthropic` from the SDK satisfies the protocol.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

from .. import lease, tool_ledger, tool_turn
from ..coalescer import make_token_coalescer
from ..emitter import RunEmitter
from ..events import CodeResultEvent, ToolFileEvent, ToolImageEvent
from ..reasoning_effort import ThinkingParams
from ..runner import (
    PendingInputDescriptor,
    RunStepContext,
    RunStepFn,
    RunStepOutcome,
    SpawnDescriptor,
)
from ..tools import (
    ToolDescriptor,
    ToolError,
    tool_to_anthropic_param,
)
from ..tools.spawn_subagent import parse_spawn_specs

logger = structlog.get_logger(__name__)


class _AnthropicStream(Protocol):
    """The streaming reader. The real SDK exposes more
    (`until_done()`, etc.); we need its raw events (text deltas and the
    closing `message_stop`), the typed text iterator (one-shot callers)
    and the final-message accessor for tool blocks."""

    def __aiter__(self) -> AsyncIterator[Any]: ...

    @property
    def text_stream(self) -> AsyncIterator[str]: ...

    async def get_final_message(self) -> Any: ...


class _AnthropicStreamCtx(Protocol):
    """Async-context-manager surface a streaming call returns —
    `async with client.messages.stream(...) as stream:`. The SDK's
    actual return type is a private subclass of this shape; the
    Protocol lets fakes implement only the bits we touch."""

    async def __aenter__(self) -> _AnthropicStream: ...
    async def __aexit__(self, *exc: object) -> None: ...


class _AnthropicMessages(Protocol):
    """`client.messages` — only `.stream(...)` is used here. The SDK
    accepts many kwargs; the Protocol types only what we pass."""

    def stream(
        self,
        *,
        model: str,
        max_tokens: int,
        system: str | None,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> _AnthropicStreamCtx: ...


class AsyncAnthropicClient(Protocol):
    """The slice of the Anthropic SDK this module depends on. Real:
    `from anthropic import AsyncAnthropic`. Fake: any object exposing
    `messages.stream`."""

    @property
    def messages(self) -> _AnthropicMessages: ...


def stream_says_done(event: Any) -> bool:
    """Whether a raw stream event ends the response: `message_stop`, or a
    `message_delta` carrying a stop reason (H28: a provider that leaves out
    only the terminator still finished; a cut stream loses both)."""
    kind = getattr(event, "type", None)
    if kind == "message_stop":
        return True
    if kind == "message_delta":
        return getattr(getattr(event, "delta", None), "stop_reason", None) is not None
    return False


class IncompleteStreamError(RuntimeError):
    """A model stream ended before its `message_stop` event: the response
    is incomplete (DeepSeek documents it; any provider's dropped
    connection looks the same to the SDK, which just stops iterating and
    hands back what it accumulated). Never read as an answer."""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"The model's response was cut off: the stream from {model} ended before its "
            "stop reason or message_stop."
        )


# --- Public API ----------------------------------------------------------

DEFAULT_MAX_TOKENS = 16_000
"""Output tokens per background step (wave 6, bug 13: 4096 cut long
reports). Every model the worker runs (`config/models.json`'s
`anthropic/*`: Sonnet 4.6, Haiku 4.5) takes at least 64k, and the call
streams, so a high ceiling costs nothing until it is used. An answer cut
at it anyway is continued (`MAX_TOKENS_CONTINUE`), never settled."""

MAX_TOKENS_CONTINUE = (
    "Your previous reply was cut off by the output limit. Continue exactly "
    "where it stopped — don't repeat anything, don't start over."
)
"""The user turn after an answer cut at `max_tokens`: the next step
writes the rest, and the run's text (every step's tokens) reads as one."""


@dataclass(frozen=False)
class AnthropicStepConfig:
    """All inputs the step fn closes over.

    `messages` is mutated in place by the step fn — when the model
    calls tools, we append the assistant turn + tool_result turns so
    the next step (runner re-invokes us) has them.

    `tools` is the descriptors the model is allowed to call this run.
    Empty list = text-only, same as Phase 2b-1 behaviour (the step
    settles on first call). The factory's `tools=None` shortcut omits
    the `tools` kwarg entirely so the SDK doesn't pay for an empty
    tools array.
    """

    client: AsyncAnthropicClient
    model: str
    system: str | None
    messages: list[dict[str, Any]]
    tools: list[ToolDescriptor] = field(default_factory=list)
    # Set of tool names that require human approval before they run.
    # When the model emits a `tool_use` block for one of these the
    # step fn captures it as a `pending_input` and returns without
    # executing. The runner returns `kind="suspended"`; the executor
    # saves the checkpoint and emits the approval request. Set
    # source: `checkpoint.config.requireApprovalFor` from the TS
    # route + the always-gated `askUser` tool name when it lands.
    gated_tool_names: set[str] = field(default_factory=set)
    max_tokens: int = DEFAULT_MAX_TOKENS
    # Extended thinking for the run's reasoning tier
    # (`reasoning_effort.thinking_params`), sent on every call that may
    # think (`_turn_can_think`) with `max_tokens` raised to fit it.
    thinking: ThinkingParams | None = None


def make_anthropic_step_fn(config: AnthropicStepConfig) -> RunStepFn:
    """Build a `RunStepFn` bound to one run's config.

    Each invocation runs **one** `messages.stream` call: it streams
    text deltas through a coalescer into the emitter, walks the final
    message for any `tool_use` blocks, invokes each, and appends the
    assistant + tool_result messages so the runner's next iteration
    continues the conversation. Returns `done=True` only when the
    model produced a final answer (no tool calls in the response).
    """

    tools_param = [tool_to_anthropic_param(t) for t in config.tools] if config.tools else None
    tools_by_name = {t.name: t for t in config.tools}

    async def run_step(ctx: RunStepContext) -> RunStepOutcome:
        async def emit_token(text: str, *, channel: str) -> None:
            if channel == "text":
                await ctx.emitter.token(text, channel="text")
            else:
                await ctx.emitter.token(text, channel="reasoning")

        coalescer = make_token_coalescer(emit_token)

        kwargs: dict[str, Any] = {
            "model": config.model,
            "max_tokens": config.max_tokens,
            "messages": sendable_messages(config.messages),
        }
        # Omitted, never null: the API takes a string or blocks (a task
        # without a workspace prompt has none).
        if config.system:
            kwargs["system"] = config.system
        if tools_param is not None:
            kwargs["tools"] = tools_param
        if config.thinking is not None and _turn_can_think(config.messages):
            kwargs["thinking"] = config.thinking.thinking
            kwargs["max_tokens"] = max(config.max_tokens, config.thinking.max_tokens)
        stream_ctx = config.client.messages.stream(**kwargs)

        try:
            async with stream_ctx as stream:
                # The raw events, not `text_stream` (which hides the rest):
                # a stream is complete only once it says it's done (H28).
                stopped = False
                async for event in stream:
                    kind = getattr(event, "type", None)
                    if stream_says_done(event):
                        stopped = True
                    elif kind == "content_block_delta":
                        delta = getattr(event, "delta", None)
                        text = getattr(delta, "text", None)
                        if getattr(delta, "type", None) == "text_delta" and text:
                            await coalescer.push("text", text)
                if not stopped:
                    raise IncompleteStreamError(config.model)
                final_message = await stream.get_final_message()
        finally:
            # Always flush whatever's buffered, even if the stream
            # raised mid-flight — partial output is better than dropped
            # text in `run_events`. The exception still propagates;
            # the runner wraps it as `result: failed`.
            await coalescer.flush_all()

        # Walk the final message's content blocks. `tool_use` blocks
        # tell us which tools to invoke; `text` blocks are already
        # streamed via `text_stream` above so we don't re-emit them.
        content_blocks = _coerce_content_blocks(final_message)
        if _stop_reason(final_message) == "max_tokens":
            # Cut at the output limit: never an answer (bug 13). A tool call
            # in it may be cut too — none runs; the model calls it again.
            # The next step continues the text.
            kept = [b for b in content_blocks if _block_type(b) != "tool_use"]
            logger.warning(
                "anthropic_step.max_tokens", dropped_calls=len(content_blocks) - len(kept)
            )
            if kept:
                config.messages.append({"role": "assistant", "content": kept})
            config.messages.append(
                {"role": "user", "content": [{"type": "text", "text": MAX_TOKENS_CONTINUE}]}
            )
            return RunStepOutcome(done=False)
        tool_use_blocks = [b for b in content_blocks if _block_type(b) == "tool_use"]

        if not tool_use_blocks:
            # No tools requested — the model's done. Append the
            # assistant turn so a downstream continuation (HITL resume)
            # has the full history, then settle.
            config.messages.append({"role": "assistant", "content": content_blocks})
            return RunStepOutcome(done=True)

        # Tools requested. Every call gets exactly one result (`tool_turn`):
        # the ungated ones run now — each once, whatever else the turn
        # holds — and their results wait in the ledger (checkpointed, so a
        # pause or a crash keeps them) for the calls that need the user or
        # sub-agents. The turn is saved before any call runs: a worker
        # death never asks the model for it again, and a run cancelled
        # during the model call runs nothing.
        config.messages.append({"role": "assistant", "content": content_blocks})
        calls = tool_turn.calls_of(tool_use_blocks)
        ask, spawns = tool_turn.classify(calls, config.gated_tool_names)
        for call in calls:
            await ctx.emitter.tool_input(
                tool_call_id=call.id, tool_name=call.name, args=dict(call.args)
            )
        ledger = tool_ledger.current()
        if ledger is not None:
            await ledger.record_turn(ask=ask, spawn=spawns)

        ran: list[dict[str, Any]] = []
        for call in calls:
            if call.id in ask or call.id in spawns:
                continue
            await execute_tool_call(
                ctx.emitter,
                tools_by_name.get(call.name),
                tool_call_id=call.id,
                tool_name=call.name,
                args=call.args,
                results=ran,
            )

        # The questions first, one at a time in call order, then the spawns.
        for call in calls:
            if call.id in ask:
                return RunStepOutcome(
                    done=False,
                    pending_input=PendingInputDescriptor(
                        tool_call_id=call.id, tool=call.name, args=dict(call.args)
                    ),
                )
        for call in calls:
            if call.id in spawns:
                return RunStepOutcome(
                    done=False,
                    spawn=SpawnDescriptor(tool_call_id=call.id, tasks=parse_spawn_specs(call.args)),
                )

        config.messages.append({"role": "user", "content": ran})
        if ledger is not None:
            ledger.reset()

        # Model still needs to respond after seeing the tool results.
        # The runner's loop will call us again.
        return RunStepOutcome(done=False)

    return run_step


# --- tool execution ------------------------------------------------------


async def emit_code_result(
    emitter: RunEmitter, *, tool_call_id: str, code_result: dict[str, object]
) -> None:
    """`runCode`'s output as one `code_result` part (the Next route's
    `data-code-result`, after the charts and files)."""
    results = code_result.get("results")
    await emitter.emit(
        CodeResultEvent,
        tool_call_id=tool_call_id,
        stdout=str(code_result.get("stdout") or ""),
        stderr=str(code_result.get("stderr") or ""),
        results=tuple(r for r in results if isinstance(r, dict))
        if isinstance(results, list | tuple)
        else (),
    )


async def execute_tool_call(
    emitter: RunEmitter,
    descriptor: ToolDescriptor | None,
    *,
    tool_call_id: str,
    tool_name: str,
    args: dict[str, Any],
    results: list[dict[str, Any]],
    approved: bool = False,
) -> None:
    """Run one tool call: emit its `tool_output` (plus a `step_error`
    on failure) and append its `tool_result` block to `results`.

    With a bound ledger every result is checkpointed (`record_finished`),
    so a finished call never runs again. A side-effecting tool (see
    `tool_ledger`; `approved`: the user approved this very call, which
    makes it one whatever the gates say now) is also marked before it
    runs (`record_started`) — so a worker that dies mid-execution leaves a
    checkpoint saying so, and the reclaimed run does not run it again.
    Shared by the step fn and the executor's turn resolution."""
    ledger = tool_ledger.current()
    if descriptor is None:
        msg = (
            f'Approved, but the tool "{tool_name}" is not available for this run any more; '
            "it did not run."
            if approved
            else f"unknown tool: {tool_name}"
        )
        await emitter.step_error(msg, will_retry=True)
        await emitter.tool_output(tool_call_id=tool_call_id, tool_name=tool_name, summary=msg)
        results.append(_make_tool_result_block(tool_call_id, msg, is_error=True))
        if ledger is not None:
            await ledger.record_finished(results[-1])
        return

    if ledger is not None and (approved or ledger.is_side_effecting(tool_name, descriptor)):
        await ledger.record_started(tool_call_id)

    # Last gate before a side effect: a worker whose job lease was
    # taken over must not run the tool (the new owner will).
    # Raises `LeaseLostError` — a BaseException, so the broad
    # `except Exception` below can't turn it into a tool error.
    lease.check_current()
    try:
        result = await descriptor.execute(dict(args))
    except ToolError as exc:
        await emitter.step_error(str(exc), will_retry=True)
        await emitter.tool_output(tool_call_id=tool_call_id, tool_name=tool_name, summary=str(exc))
        results.append(_make_tool_result_block(tool_call_id, str(exc), is_error=True))
    except Exception as exc:
        # Unexpected exception — log + feed a generic error back to the
        # model so it can choose a different strategy. Don't propagate;
        # the model usually recovers and we don't want one flaky tool to
        # fail the whole run.
        msg = f"tool error: {exc.__class__.__name__}"
        logger.warning("tool.execute.failed", tool=tool_name, error=str(exc))
        await emitter.step_error(msg, will_retry=True)
        await emitter.tool_output(tool_call_id=tool_call_id, tool_name=tool_name, summary=msg)
        results.append(_make_tool_result_block(tool_call_id, msg, is_error=True))
    else:
        await emitter.tool_output(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            summary=result.summary,
            results=result.source_results,
        )
        if result.images:
            # The images reach the user as a `tool_image` part, as on an
            # interactive run (`chat_loop.emit_tool_run`) — the only place a
            # data URL (`localFilesOnly`, Q71) can go.
            await emitter.emit(
                ToolImageEvent,
                tool_call_id=tool_call_id,
                mode=result.image_mode,
                images=tuple(
                    {"id": f"{tool_call_id}-{i}", **img, "mode": result.image_mode}
                    for i, img in enumerate(result.images)
                ),
            )
        if result.files:
            # Wave 8: `runCode`'s files (they were dropped here before).
            await emitter.emit(
                ToolFileEvent,
                tool_call_id=tool_call_id,
                files=tuple(
                    {"id": f"{tool_call_id}-file-{i}", **f} for i, f in enumerate(result.files)
                ),
            )
        if result.code_result is not None:
            await emit_code_result(
                emitter, tool_call_id=tool_call_id, code_result=result.code_result
            )
        results.append(_make_tool_result_block(tool_call_id, result.text, is_error=False))

    if ledger is not None:
        await ledger.record_finished(results[-1])


# --- helpers -------------------------------------------------------------


_THINKING_BLOCKS = frozenset({"thinking", "redacted_thinking"})


def _turn_can_think(messages: list[dict[str, Any]]) -> bool:
    """Whether a call on `messages` may enable extended thinking — the
    native harness's rule (`runs/native_harness._turn_can_think`): with
    thinking on, Anthropic requires every assistant turn continuing the
    current tool-use turn to open with a thinking block. A fresh turn
    always can; a continued one only if its assistant turns thought."""
    for m in reversed(messages):
        content = m.get("content")
        blocks = content if isinstance(content, list) else []
        if m.get("role") == "user":
            if isinstance(content, str) or any(
                isinstance(b, dict) and b.get("type") != "tool_result" for b in blocks
            ):
                return True
            continue
        first = blocks[0] if blocks else None
        if not isinstance(first, dict) or first.get("type") not in _THINKING_BLOCKS:
            return False
    return True


def _coerce_content_blocks(final_message: Any) -> list[dict[str, Any]]:
    """Normalise the SDK's `final_message.content` into a list of
    dicts. The SDK returns typed Pydantic models; tests pass plain
    dicts. We accept both by routing through `model_dump` when
    available."""
    raw_content = getattr(final_message, "content", None)
    if raw_content is None and isinstance(final_message, dict):
        raw_content = final_message.get("content")
    blocks: list[dict[str, Any]] = []
    for item in raw_content or []:
        if isinstance(item, dict):
            blocks.append(item)
            continue
        # Try Pydantic .model_dump() first; fall back to __dict__.
        dump = getattr(item, "model_dump", None)
        if callable(dump):
            blocks.append(dump())
            continue
        blocks.append(dict(item.__dict__))
    return blocks


def sendable_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`messages` as the Messages API takes them.

    Assistant turns are kept as `model_dump()`s of the SDK's response
    blocks, whose fields aren't all request params: `parsed_output` (the
    SDK's `__api_exclude__`, which it only applies to model objects, not
    to dicts) and optional ones dumped as null. Done on send, so turns
    already saved in checkpoints are covered too."""
    out: list[dict[str, Any]] = []
    for message in messages:
        content = message.get("content")
        if message.get("role") == "assistant" and isinstance(content, list):
            content = [
                {k: v for k, v in block.items() if v is not None and k != "parsed_output"}
                if isinstance(block, dict)
                else block
                for block in content
            ]
            message = {**message, "content": content}
        out.append(message)
    return out


def _stop_reason(final_message: Any) -> str | None:
    """`final_message.stop_reason` (an SDK model, or a fake's dict)."""
    value = getattr(final_message, "stop_reason", None)
    if value is None and isinstance(final_message, dict):
        value = final_message.get("stop_reason")
    return value if isinstance(value, str) else None


def _block_type(block: dict[str, Any]) -> str | None:
    val = block.get("type")
    return val if isinstance(val, str) else None


def _make_tool_result_block(
    tool_use_id: str,
    content: str,
    *,
    is_error: bool,
) -> dict[str, Any]:
    """Build an Anthropic `tool_result` content block. The SDK accepts
    either a string `content` or a list of text/image blocks; we use
    the simpler string form. `is_error: true` is the documented way
    to signal that the tool failed without breaking the conversation."""
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": content,
    }
    if is_error:
        block["is_error"] = True
    return block


__all__ = [
    "DEFAULT_MAX_TOKENS",
    "MAX_TOKENS_CONTINUE",
    "AnthropicStepConfig",
    "AsyncAnthropicClient",
    "IncompleteStreamError",
    "execute_tool_call",
    "make_anthropic_step_fn",
    "stream_says_done",
]
