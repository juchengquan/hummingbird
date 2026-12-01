"""A streamed call's token usage, as DeepSeek and Anthropic report it.

DeepSeek: "Use the final `message_delta.usage` as the request's token
usage. Do not add it to `message_start` usage." Anthropic's
`message_delta` usage is cumulative too, and may carry only the output.
Real SDK, as in `test_stream_incomplete.py`.
"""

from __future__ import annotations

from agent_py.chat_loop import UsageMeter, run_turn_loop

from .test_stream_incomplete import ANSWER, _client, _emitter, _sse


async def test_usage_is_read_from_the_final_message_delta() -> None:
    """DeepSeek reports a call's usage only in its final `message_delta`
    (its `message_start` carries placeholders). So the final one wins,
    field by field."""
    client, _ = _client(
        _sse(
            ANSWER,
            start_usage={"input_tokens": 0, "output_tokens": 0},
            final_usage={
                "input_tokens": 120,
                "output_tokens": 30,
                "cache_read_input_tokens": 50,
            },
        )
    )
    meter = UsageMeter()
    await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="deepseek-flash",
        messages=[{"role": "user", "content": "go"}],
        usage=meter,
    )
    (usage,) = meter.totals()
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (170, 30, 50)


async def test_usage_keeps_message_start_counts_the_delta_does_not_repeat() -> None:
    """Anthropic's usual shape: prompt counts in `message_start`, only the
    output in `message_delta`."""
    client, _ = _client(
        _sse(
            ANSWER,
            start_usage={"input_tokens": 100, "output_tokens": 1, "cache_read_input_tokens": 7},
            final_usage={"output_tokens": 30},
        )
    )
    meter = UsageMeter()
    await run_turn_loop(
        client=client,
        emitter=_emitter(),
        model="claude-sonnet-4-6",
        messages=[{"role": "user", "content": "go"}],
        usage=meter,
    )
    (usage,) = meter.totals()
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (107, 30, 7)
