"""The sampling settings our one-shot calls send, as the real SDK sends them.

`anthropic` 1.x dropped `temperature` / `top_p` / `top_k` from its method
signatures (a `TypeError`), while API version `2023-06-01` — what 1.x
sends — still takes them, and these calls rely on their values. So they
ride in `extra_body` (harness-trials wave 1, H17). The fakes elsewhere take
any kwargs; here the SDK streams from an in-process transport, so a
keyword the SDK refuses fails the test, and the request body is checked.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic

from agent_py import chat
from agent_py.editor_ai.command import COMPLETE_TEMPERATURE, complete_text
from agent_py.extract_table import (
    EXTRACT_TABLE_TEMPERATURE,
    generate_structured_extraction,
    generate_text,
)
from agent_py.extract_table import (
    STRUCTURED_TOOL_NAME as TABLE_TOOL,
)
from agent_py.memory_extract import (
    MEMORY_EXTRACT_TEMPERATURE,
    generate_extraction,
)
from agent_py.memory_extract import (
    STRUCTURED_TOOL_NAME as MEMORY_TOOL,
)


def _sse(block: dict[str, Any]) -> bytes:
    """One streamed message holding `block` (a text or tool_use block)."""
    if block["type"] == "text":
        start: dict[str, Any] = {"type": "text", "text": ""}
        delta: dict[str, Any] = {"type": "text_delta", "text": block["text"]}
        stop_reason = "end_turn"
    else:
        start = {**block, "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        stop_reason = "tool_use"
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-4-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": start},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 1},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _client(block: dict[str, Any]) -> tuple[AsyncAnthropic, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, content=_sse(block), headers={"content-type": "text/event-stream"}
        )

    client = AsyncAnthropic(
        api_key="test",
        base_url="http://model.test",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )
    return client, sent


async def test_suggestions_send_their_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat, "default_api_model_id", lambda: "claude-haiku-4-5")
    client, sent = _client({"type": "text", "text": '["One?", "Two?", "Three?"]'})

    chips = await chat.generate_suggestions(client=client, user_text="Hi", assistant_reply="Hello.")

    assert chips == ["One?", "Two?", "Three?"]
    assert [body["temperature"] for body in sent] == [0.7]


async def test_table_extraction_sends_its_temperature() -> None:
    client, sent = _client(
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": TABLE_TOOL,
            "input": {"columns": [{"id": "name", "label": "Name"}], "rows": []},
        }
    )

    await generate_structured_extraction(client=client, model="claude-haiku-4-5", prompt="p")

    assert sent[0]["temperature"] == EXTRACT_TABLE_TEMPERATURE


async def test_table_text_fallback_sends_its_temperature() -> None:
    client, sent = _client({"type": "text", "text": "a table"})

    text = await generate_text(client=client, model="claude-haiku-4-5", prompt="p")

    assert text == "a table"
    assert sent[0]["temperature"] == EXTRACT_TABLE_TEMPERATURE


async def test_memory_extraction_sends_its_temperature() -> None:
    client, sent = _client(
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": MEMORY_TOOL,
            "input": {"summary": "", "facts": []},
        }
    )

    await generate_extraction(client=client, model="claude-haiku-4-5", prompt="p")

    assert sent[0]["temperature"] == MEMORY_EXTRACT_TEMPERATURE


async def test_ghost_text_sends_its_temperature() -> None:
    client, sent = _client({"type": "text", "text": "and so on"})

    out = [
        chunk
        async for chunk in complete_text(
            client=client, model="claude-haiku-4-5", block_text="Once", prefix=None
        )
    ]

    assert "".join(out) == "and so on"
    assert sent[0]["temperature"] == COMPLETE_TEMPERATURE
