"""A model stream that ends before it says it's done is incomplete (H20, H28).

"Done" is its `message_stop`, or a `message_delta` carrying a stop reason
(H28: a provider that leaves out only the terminator still finished; a cut
stream loses both).

DeepSeek's Anthropic endpoint documents it (a connection closed before
`message_stop` is an incomplete response), and it holds for any provider:
the SDK just stops iterating when the body ends, and hands back whatever
it accumulated. So the chat loop and the background step fn refuse to
read such a stream as an answer — or run a tool call it may have cut.

Real SDK over an in-process transport, as in `test_anthropic_payloads.py`.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic

from agent_py.chat_loop import LoopFailed, LoopSucceeded, run_turn_loop
from agent_py.emitter import RunEmitter
from agent_py.providers.anthropic_provider import (
    AnthropicStepConfig,
    IncompleteStreamError,
    make_anthropic_step_fn,
)
from agent_py.runner import RunStepContext
from agent_py.tools.registry import ToolDescriptor, ToolInvocationResult

#: Where the body stops: the whole stream, or cut after `message_delta`
#: (everything but the terminator), or mid-content (no `message_delta`).
Cut = str


def _sse(
    blocks: list[dict[str, Any]],
    *,
    cut: Cut = "none",
    start_usage: dict[str, int] | None = None,
    final_usage: dict[str, int] | None = None,
) -> bytes:
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": "deepseek-flash",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": start_usage or {"input_tokens": 1, "output_tokens": 1},
            },
        }
    ]
    for index, block in enumerate(blocks):
        deltas: list[dict[str, Any]]
        if block["type"] == "text":
            start = {"type": "text", "text": ""}
            deltas = [{"type": "text_delta", "text": block["text"]}]
        elif block["type"] == "thinking":
            # A `signature_delta` only when the block has one (DeepSeek's
            # docs don't say its thinking blocks carry one).
            start = {"type": "thinking", "thinking": ""}
            deltas = [{"type": "thinking_delta", "thinking": block["thinking"]}]
            if "signature" in block:
                deltas.append({"type": "signature_delta", "signature": block["signature"]})
        else:
            start = {**block, "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": json.dumps(block["input"])}]
        events.append({"type": "content_block_start", "index": index, "content_block": start})
        events += [
            {"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas
        ]
        if cut != "content":
            events.append({"type": "content_block_stop", "index": index})
    stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
    if cut != "content":
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": final_usage or {"output_tokens": 1},
            }
        )
    if cut == "none":
        events.append({"type": "message_stop"})
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _client(*bodies: bytes) -> tuple[AsyncAnthropic, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, content=bodies[len(sent) - 1], headers={"content-type": "text/event-stream"}
        )

    client = AsyncAnthropic(
        api_key="test",
        base_url="http://model.test",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )
    return client, sent


def _lookup(ran: list[dict[str, Any]]) -> ToolDescriptor:
    async def execute(args: dict[str, Any]) -> ToolInvocationResult:
        ran.append(args)
        return ToolInvocationResult(text="found", summary="found")

    return ToolDescriptor(
        name="lookup",
        description="Look up.",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
        execute=execute,
    )


def _emitter() -> RunEmitter:
    async def sink(_event: object) -> None:
        return None

    return RunEmitter(run_id="r", sink=sink)


ANSWER = [{"type": "text", "text": "The answer is"}]
CALL = [
    {"type": "text", "text": "Looking."},
    {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}},
]


# --- the interactive loop ----------------------------------------------------------


@pytest.mark.parametrize("with_tools", [False, True])
async def test_the_chat_loop_fails_a_stream_cut_before_it_is_done(with_tools: bool) -> None:
    client, _ = _client(_sse(ANSWER, cut="content"))
    answered: list[str] = []

    async def on_answer(text: str) -> None:
        answered.append(text)

    result = await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="deepseek-flash",
        messages=[{"role": "user", "content": "go"}],
        tools=[_lookup([])] if with_tools else (),
        on_answer=on_answer,
    )
    assert isinstance(result.outcome, LoopFailed)
    assert result.outcome.code == "upstream"
    assert "message_stop" in result.outcome.message
    assert answered == []  # never settled as an answer
    assert result.step_open


async def test_the_chat_loop_runs_no_tool_call_from_a_cut_stream() -> None:
    ran: list[dict[str, Any]] = []
    client, sent = _client(_sse(CALL, cut="content"))
    messages: list[dict[str, Any]] = [{"role": "user", "content": "go"}]
    result = await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="deepseek-flash",
        messages=messages,
        tools=[_lookup(ran)],
    )
    assert isinstance(result.outcome, LoopFailed)
    assert ran == []
    assert len(sent) == 1
    assert messages == [{"role": "user", "content": "go"}]  # the cut turn isn't kept


@pytest.mark.parametrize("cut", ["none", "message_stop"], ids=["message_stop", "stop_reason_only"])
async def test_the_chat_loop_still_takes_a_complete_stream(cut: Cut) -> None:
    """`stop_reason_only`: a provider that sends the stop reason but leaves
    out `message_stop` (H28) still finished."""
    ran: list[dict[str, Any]] = []
    client, sent = _client(_sse(CALL, cut=cut), _sse([{"type": "text", "text": "Done."}], cut=cut))
    result = await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="deepseek-flash",
        messages=[{"role": "user", "content": "go"}],
        tools=[_lookup(ran)],
    )
    assert isinstance(result.outcome, LoopSucceeded)
    assert ran == [{"q": "x"}]
    assert result.text == "Looking.Done."
    assert len(sent) == 2


# --- the background step fn ----------------------------------------------------------


def _step(client: AsyncAnthropic, messages: list[dict[str, Any]], ran: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    return make_anthropic_step_fn(
        AnthropicStepConfig(
            client=client,
            model="deepseek-flash",
            system=None,
            messages=messages,
            tools=[_lookup(ran)],
        )
    )


@pytest.mark.parametrize("blocks", [ANSWER, CALL], ids=["answer", "call"])
async def test_the_step_fn_raises_on_a_stream_cut_before_it_is_done(
    blocks: list[dict[str, Any]],
) -> None:
    ran: list[dict[str, Any]] = []
    client, _ = _client(_sse(blocks, cut="content"))
    messages: list[dict[str, Any]] = [{"role": "user", "content": "go"}]
    emitter = _emitter()
    await emitter.start_step()
    with pytest.raises(IncompleteStreamError, match="message_stop"):
        await _step(client, messages, ran)(RunStepContext(step=emitter.step, emitter=emitter))
    assert ran == []
    assert messages == [{"role": "user", "content": "go"}]


@pytest.mark.parametrize("cut", ["none", "message_stop"], ids=["message_stop", "stop_reason_only"])
async def test_the_step_fn_still_settles_a_complete_stream(cut: Cut) -> None:
    ran: list[dict[str, Any]] = []
    client, _ = _client(_sse(ANSWER, cut=cut))
    emitter = _emitter()
    await emitter.start_step()
    outcome = await _step(client, [{"role": "user", "content": "go"}], ran)(
        RunStepContext(step=emitter.step, emitter=emitter)
    )
    assert outcome.done
