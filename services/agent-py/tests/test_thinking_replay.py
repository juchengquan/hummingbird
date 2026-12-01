"""Thinking blocks go back to the model, unchanged, while a tool-use turn
continues (H20).

DeepSeek: "In thinking mode, pass back the assistant's complete `content`
array, including `thinking` and tool-use blocks", else a 400. Anthropic
requires the same of signed blocks. DeepSeek's docs don't say its
thinking blocks carry a `signature`, so a block without one must survive
too. Real SDK over an in-process transport (`test_stream_incomplete.py`).
"""

from __future__ import annotations

from typing import Any

import pytest

from agent_py.chat_loop import LoopSucceeded, run_turn_loop
from agent_py.executor import _normalise_content_blocks
from agent_py.providers.anthropic_provider import AnthropicStepConfig, make_anthropic_step_fn
from agent_py.runner import RunStepContext

from .test_stream_incomplete import _client, _emitter, _lookup, _sse

SIGNED = {"type": "thinking", "thinking": "Let me look it up.", "signature": "sig-1"}
UNSIGNED = {"type": "thinking", "thinking": "Let me look it up."}
CALL = {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}}
DONE = [{"type": "text", "text": "Done."}]


def _replayed(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The assistant turn the second request sends back."""
    (turn,) = [m for m in body["messages"] if m["role"] == "assistant"]
    content: list[dict[str, Any]] = turn["content"]
    return content


@pytest.mark.parametrize("thought", [SIGNED, UNSIGNED], ids=["signed", "unsigned"])
async def test_the_chat_loop_sends_the_thinking_back(thought: dict[str, Any]) -> None:
    client, sent = _client(_sse([thought, CALL]), _sse(DONE))
    result = await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="deepseek-flash",
        messages=[{"role": "user", "content": "go"}],
        tools=[_lookup([])],
        thinking={"type": "enabled", "budget_tokens": 2048},
    )
    assert isinstance(result.outcome, LoopSucceeded)
    replayed = _replayed(sent[1])
    assert replayed[0] == thought
    assert replayed[1]["type"] == "tool_use"
    # The results answer the call first in the next user turn.
    assert sent[1]["messages"][-1]["content"][0]["type"] == "tool_result"


@pytest.mark.parametrize("thought", [SIGNED, UNSIGNED], ids=["signed", "unsigned"])
async def test_the_step_fn_sends_the_thinking_back(thought: dict[str, Any]) -> None:
    client, sent = _client(_sse([thought, CALL]), _sse(DONE))
    step = make_anthropic_step_fn(
        AnthropicStepConfig(
            client=client,
            model="deepseek-flash",
            system=None,
            messages=[{"role": "user", "content": "go"}],
            tools=[_lookup([])],
        )
    )
    emitter = _emitter()
    for _ in range(2):
        await emitter.start_step()
        await step(RunStepContext(step=emitter.step, emitter=emitter))
        await emitter.end_step()
    assert _replayed(sent[1])[0] == thought


@pytest.mark.parametrize("thought", [SIGNED, UNSIGNED], ids=["signed", "unsigned"])
def test_a_checkpointed_turn_keeps_its_thinking(thought: dict[str, Any]) -> None:
    """A background run's checkpoint is read back through the executor's
    block translation (a resume, a reclaimed job): its thinking blocks are
    kept as they were, signed or not."""
    assert _normalise_content_blocks([dict(thought), dict(CALL)]) == [thought, CALL]
