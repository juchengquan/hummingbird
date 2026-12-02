"""Harness trials wave 4 — the `deep` agent (`runs/deep_harness.py`).

The real LangChain deepagents graph on the real `ChatAnthropic` and the
real Anthropic SDK, whose transport is an in-process `httpx2.MockTransport`
playing scripted Anthropic SSE (`_Wire`): each model call takes the next
`Reply`, and every request body is kept — so these tests pin the wire too.
No network. The run driver is played by `_drive`: a list sink and an
`asyncio.Event` cancel signal, as in `test_native_harness.py`.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic

from agent_py.emitter import RunEmitter
from agent_py.events import (
    TaskEvent,
    TokenEvent,
    ToolFileEvent,
    ToolImageEvent,
    ToolInputEvent,
    ToolOutputEvent,
)
from agent_py.model_routes import ModelTarget
from agent_py.runs.deep_harness import (
    HARNESS_NAME,
    DeepHarness,
    RunSaver,
    build_deep_harness,
    checkpoint_size,
    stub_client_factory,
)
from agent_py.runs.harness import HarnessResult, ResumeAnswer, RunInput
from agent_py.runs.harness_hooks import DEFAULT_HOOKS
from agent_py.runs.hook_types import HarnessHooks, ResolvedModel
from agent_py.runs.model import Cancelled, Failed, Interrupted, Succeeded
from agent_py.runs.native_harness import DECLINED_APPROVAL, Toolset
from agent_py.settings import Settings
from agent_py.tools.ask_user import build_ask_user_tool
from agent_py.tools.registry import ToolDescriptor, ToolError, ToolInvocationResult
from agent_py.tools.render_ui import build_render_ui_tool

MODEL = "anthropic/claude-sonnet-4.6"
API_ID = "upstream-model"

# --- the scripted wire ------------------------------------------------------------------


def text(t: str) -> dict[str, Any]:
    return {"type": "text", "text": t}


def thought(t: str) -> dict[str, Any]:
    return {"type": "thinking", "thinking": t, "signature": "sig"}


def call(cid: str, name: str, **args: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": cid, "name": name, "input": args}


@dataclass
class Reply:
    """One model call's streamed answer."""

    blocks: list[dict[str, Any]] = field(default_factory=list)
    hang: bool = False
    """Stream the first block's start, then never finish (until cancelled)."""
    cut: bool = False
    """End the stream without a stop reason (H28)."""
    status: int = 200
    usage: tuple[int, int] = (7, 3)


def _events(reply: Reply) -> list[dict[str, Any]]:
    inp, out = reply.usage
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": API_ID,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": inp, "output_tokens": 1},
            },
        }
    ]
    stop = "end_turn"
    for i, b in enumerate(reply.blocks):
        if b["type"] == "text":
            events.append({"type": "content_block_start", "index": i, "content_block": text("")})
            # Two deltas, so streaming is visible.
            half = max(1, len(b["text"]) // 2)
            for piece in (b["text"][:half], b["text"][half:]):
                if piece:
                    events.append(
                        {
                            "type": "content_block_delta",
                            "index": i,
                            "delta": {"type": "text_delta", "text": piece},
                        }
                    )
        elif b["type"] == "thinking":
            events.append(
                {
                    "type": "content_block_start",
                    "index": i,
                    "content_block": {"type": "thinking", "thinking": "", "signature": ""},
                }
            )
            events.append(
                {
                    "type": "content_block_delta",
                    "index": i,
                    "delta": {"type": "thinking_delta", "thinking": b["thinking"]},
                }
            )
            events.append(
                {
                    "type": "content_block_delta",
                    "index": i,
                    "delta": {"type": "signature_delta", "signature": b["signature"]},
                }
            )
        else:
            stop = "tool_use"
            events.append(
                {"type": "content_block_start", "index": i, "content_block": {**b, "input": {}}}
            )
            events.append(
                {
                    "type": "content_block_delta",
                    "index": i,
                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])},
                }
            )
        events.append({"type": "content_block_stop", "index": i})
    if not reply.cut:
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"input_tokens": inp, "output_tokens": out},
            }
        )
        events.append({"type": "message_stop"})
    return events


def _sse(events: list[dict[str, Any]]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class _Wire:
    """An `AsyncAnthropic` whose every `/v1/messages` call plays the next
    `Reply`; `requests` keeps each request body."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.hanging = asyncio.Event()
        self.closed = asyncio.Event()

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(dict(request.headers))
        if not self.replies:
            raise AssertionError("unexpected model call")
        reply = self.replies.pop(0)
        if reply.status != 200:
            return httpx2.Response(
                reply.status,
                json={"type": "error", "error": {"type": "api_error", "message": "boom"}},
            )
        events = _events(reply)
        if not reply.hang:
            return httpx2.Response(
                200, content=_sse(events), headers={"content-type": "text/event-stream"}
            )
        wire = self

        async def body() -> AsyncIterator[bytes]:
            yield _sse(events[:2])
            wire.hanging.set()
            try:
                await asyncio.sleep(3600)
            finally:
                wire.closed.set()
            yield b""

        return httpx2.Response(200, content=body(), headers={"content-type": "text/event-stream"})

    def client(self) -> AsyncAnthropic:
        return AsyncAnthropic(
            api_key="test-key",
            base_url="http://model.test",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle)),
        )


# --- tools --------------------------------------------------------------------------------


def tool(name: str, *, result: str | None = None, fail: bool = False) -> ToolDescriptor:
    calls: list[dict[str, Any]] = []

    async def execute(args: dict[str, Any]) -> ToolInvocationResult:
        calls.append(args)
        if fail:
            raise ToolError("it broke")
        return ToolInvocationResult(text=result or f"{name} full result", summary=f"{name} ok")

    d = ToolDescriptor(
        name=name,
        description=f"The {name} tool.",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
        execute=execute,
    )
    object.__setattr__(d, "calls", calls)  # frozen dataclass; test-only handle
    return d


def toolset(
    *tools: ToolDescriptor, gated: frozenset[str] = frozenset()
) -> Callable[[RunInput], Any]:
    async def build(_run_input: RunInput) -> Toolset:
        return Toolset(
            tools={t.name: t for t in (*tools, build_ask_user_tool(), build_render_ui_tool())},
            gated=gated,
        )

    return build


# --- the driver ------------------------------------------------------------------------------


def _hooks(provider: str | None = "gateway", fallbacks: tuple[str, ...] = ()) -> HarnessHooks:
    """The default hooks, resolving every run to one target on `provider`."""

    async def resolve(_ri: RunInput, opts: Any, _ctx: Any) -> ResolvedModel:
        catalog = opts.model or MODEL
        return ResolvedModel(
            catalog_id=catalog,
            api_id=API_ID,
            target=ModelTarget(catalog, API_ID, provider, fallbacks),
        )

    return dataclasses.replace(DEFAULT_HOOKS, resolve_model=resolve)


@dataclass
class _Run:
    result: HarnessResult
    events: list[TaskEvent]
    wire: _Wire

    def kinds(self) -> list[str]:
        return [e.kind for e in self.events]

    def request(self, i: int = 0) -> dict[str, Any]:
        return self.wire.requests[i]


def user(content: Any, mid: str = "u1") -> dict[str, Any]:
    return {"id": mid, "role": "user", "content": content}


def run_input(
    messages: list[dict[str, Any]] | None = None,
    *,
    run_id: str = "run-1",
    options: dict[str, Any] | None = None,
    **kw: Any,
) -> RunInput:
    values: dict[str, Any] = {
        "run_id": run_id,
        "thread_id": "thread-1",
        "mode": "interactive",
        "user_id": "user-1",
        "messages": tuple(messages or [user("hi")]),
        "options": {"model": MODEL, **(options or {})},
        **kw,
    }
    return RunInput(**values)


def harness(
    wire: _Wire,
    *,
    tools: Callable[[RunInput], Any] | None = None,
    hooks: HarnessHooks | None = None,
    max_bytes: int = 10 * 1024 * 1024,
) -> DeepHarness:
    client = wire.client()
    return build_deep_harness(
        Settings(RUNS_CHECKPOINT_MAX_BYTES=max_bytes),
        client_factory=lambda _t: client,  # type: ignore[arg-type,return-value]
        build_tools=tools or toolset(),
        hooks=hooks or _hooks(),
        suggestions=False,
    )


async def _drive(
    wire: _Wire,
    inp: RunInput,
    *,
    tools: Callable[[RunInput], Any] | None = None,
    hooks: HarnessHooks | None = None,
    cancel: asyncio.Event | None = None,
    max_bytes: int = 10 * 1024 * 1024,
) -> _Run:
    events: list[TaskEvent] = []

    async def sink(e: TaskEvent) -> None:
        events.append(e)

    h = harness(wire, tools=tools, hooks=hooks, max_bytes=max_bytes)
    result = await h.run(inp, RunEmitter(run_id=inp.run_id, sink=sink), cancel or asyncio.Event())
    return _Run(result, events, wire)


def _balanced(events: list[TaskEvent]) -> bool:
    depth = 0
    for e in events:
        depth += {"step_start": 1, "step_end": -1}.get(e.kind, 0)
        if depth not in (0, 1):
            return False
    return depth == 0


def _stored(checkpoint: dict[str, object] | None) -> dict[str, object]:
    """What the driver stores and hands back: the JSON round trip of
    `runs.checkpoint` (jsonb)."""
    assert checkpoint is not None
    loaded: dict[str, object] = json.loads(json.dumps(checkpoint))
    return loaded


async def _resume(
    r1: _Run,
    wire: _Wire,
    answers: tuple[ResumeAnswer, ...],
    *,
    tools: Callable[[RunInput], Any] | None = None,
    options: dict[str, Any] | None = None,
    applied: list[str] | None = None,
    **kw: Any,
) -> _Run:
    async def apply() -> bool:
        if applied is not None:
            applied.append("applied")
        return True

    return await _drive(
        wire,
        run_input(
            run_id="run-2",
            options=options,
            resume=answers,
            previous_run_id="run-1",
            previous_checkpoint=_stored(r1.result.checkpoint),
            apply_answers=apply,
        ),
        tools=tools,
        **kw,
    )


# --- one run, no pause --------------------------------------------------------------------------


async def test_streamed_text_becomes_tokens_in_one_step() -> None:
    r = await _drive(_Wire(Reply([text("Hello world")])), run_input())
    assert r.kinds() == ["step_start", "token", "token", "step_end"]
    assert "".join(e.text for e in r.events if isinstance(e, TokenEvent)) == "Hello world"
    out = r.result.outcome
    assert isinstance(out, Succeeded)
    assert out.result.text == "Hello world" and not out.result.memory_tainted
    (u,) = out.usage
    assert (u.model, u.input_tokens, u.output_tokens) == (API_ID, 7, 3)
    assert r.result.checkpoint is None
    req = r.request()
    assert req["model"] == API_ID and req["stream"] is True
    assert req["messages"] == [{"role": "user", "content": "hi"}]
    # The tools: ours + deepagents' `read_file`; no planning, no sub-agents.
    assert {t["name"] for t in req["tools"]} == {"askUser", "renderUI", "read_file"}
    assert "tool_choice" not in req and "temperature" not in req
    # A non-Anthropic route: no prompt caching, no betas.
    assert "cache_control" not in json.dumps(req)
    assert "anthropic-beta" not in r.wire.headers[0]


async def test_the_system_prompt_is_the_native_harness_s() -> None:
    r = await _drive(
        _Wire(Reply([text("ok")])),
        run_input(
            [{"id": "s", "role": "system", "content": "Be brief."}, user("hi")],
            options={"systemPrompt": "You are Humm."},
        ),
    )
    assert r.request()["system"] == "You are Humm.\n\nBe brief."


async def test_the_anthropic_route_keeps_prompt_caching() -> None:
    r = await _drive(_Wire(Reply([text("ok")])), run_input(), hooks=_hooks("anthropic"))
    assert "cache_control" in json.dumps(r.request())


async def test_openrouter_backup_models_ride_in_the_body() -> None:
    r = await _drive(
        _Wire(Reply([text("ok")])), run_input(), hooks=_hooks("openrouter", ("b/one", "b/two"))
    )
    assert r.request()["models"] == ["b/one", "b/two"]


async def test_a_tool_call_runs_our_tool_and_the_model_gets_its_result() -> None:
    search = tool("webSearch", result="3 results about foxes")
    r = await _drive(
        _Wire(
            Reply([text("Looking."), call("c1", "webSearch", q="foxes")]),
            Reply([text("Foxes are canids.")]),
        ),
        run_input(),
        tools=toolset(search),
    )
    assert search.calls == [{"q": "foxes"}]  # type: ignore[attr-defined]
    assert r.kinds() == [
        "step_start",
        "token",
        "token",
        "tool_input",
        "tool_output",
        "step_end",
        "step_start",
        "token",
        "token",
        "step_end",
    ]
    tin = next(e for e in r.events if isinstance(e, ToolInputEvent))
    assert (tin.tool_call_id, tin.tool_name, tin.args) == ("c1", "webSearch", {"q": "foxes"})
    tout = next(e for e in r.events if isinstance(e, ToolOutputEvent))
    assert (tout.summary, tout.output, tout.is_error) == (
        "webSearch ok",
        "3 results about foxes",
        False,
    )
    # The tool's schema reached the model unchanged.
    wire_tool = next(t for t in r.request(0)["tools"] if t["name"] == "webSearch")
    assert wire_tool["input_schema"] == {"type": "object", "properties": {"q": {"type": "string"}}}
    # The second call carries the turn, results after the calls.
    msgs = r.request(1)["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[2]["content"][0]["tool_use_id"] == "c1"
    assert msgs[2]["content"][0]["content"] == "3 results about foxes"
    out = r.result.outcome
    assert isinstance(out, Succeeded)
    assert out.result.text == "Looking.Foxes are canids." and out.result.memory_tainted
    assert sum(u.input_tokens for u in out.usage) == 14


async def test_a_failing_tool_is_an_error_result_and_the_turn_goes_on() -> None:
    r = await _drive(
        _Wire(Reply([call("c1", "webFetch")]), Reply([text("It failed.")])),
        run_input(),
        tools=toolset(tool("webFetch", fail=True)),
    )
    assert r.kinds()[:5] == ["step_start", "tool_input", "step_error", "tool_output", "step_end"]
    assert r.request(1)["messages"][-1]["content"][0]["is_error"] is True
    assert isinstance(r.result.outcome, Succeeded)


def _imaging_tool() -> ToolDescriptor:
    async def execute(_args: dict[str, Any]) -> ToolInvocationResult:
        return ToolInvocationResult(
            text="Generated 1 image",
            summary="1 image",
            images=({"url": "https://s/1.png", "width": 8, "height": 8, "format": "png"},),
            files=(
                {"name": "fox.csv", "sizeBytes": 3, "mimeType": "text/csv", "url": "https://f"},
            ),
        )

    return ToolDescriptor(
        name="generateImage", description="Draw.", input_schema={"type": "object"}, execute=execute
    )


async def test_generated_images_and_files_follow_the_tool_result() -> None:
    r = await _drive(
        _Wire(Reply([call("c-img", "generateImage", prompt="a fox")]), Reply([text("Here.")])),
        run_input(),
        tools=toolset(_imaging_tool()),
    )
    assert r.kinds()[:6] == [
        "step_start",
        "tool_input",
        "tool_output",
        "tool_image",
        "tool_file",
        "step_end",
    ]
    image = next(e for e in r.events if isinstance(e, ToolImageEvent))
    assert image.images[0]["id"] == "c-img-0" and image.images[0]["url"] == "https://s/1.png"
    files = next(e for e in r.events if isinstance(e, ToolFileEvent))
    assert files.files[0]["id"] == "c-img-file-0"
    # The model got the tool's text, never the part.
    assert r.request(1)["messages"][-1]["content"][0]["content"] == "Generated 1 image"
    out = r.result.outcome
    assert isinstance(out, Succeeded) and not out.result.memory_tainted  # trusted tool


async def test_reasoning_streams_on_its_channel_and_effort_turns_thinking_on() -> None:
    r = await _drive(
        _Wire(Reply([thought("Let me think."), text("Answer.")])),
        run_input(options={"reasoningEffort": "low"}),
    )
    tokens = [(e.channel, e.text) for e in r.events if isinstance(e, TokenEvent)]
    assert tokens[0] == ("reasoning", "Let me think.")
    assert "".join(t for c, t in tokens if c == "text") == "Answer."
    req = r.request()
    assert req["thinking"] == {"type": "enabled", "budget_tokens": 2048}
    assert req["max_tokens"] == 2048 + 8192


async def test_attachments_reach_the_model_as_blocks() -> None:
    png = base64.b64encode(b"\x89PNG").decode()
    r = await _drive(
        _Wire(Reply([text("Seen.")])),
        run_input(
            [
                user(
                    [
                        {"type": "text", "text": "What is this?"},
                        {
                            "type": "image",
                            "source": {"type": "data", "value": png, "mimeType": "image/png"},
                        },
                    ]
                )
            ]
        ),
    )
    assert r.request()["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is this?"},
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": png},
                },
            ],
        }
    ]
    out = r.result.outcome
    assert isinstance(out, Succeeded) and out.result.memory_tainted


async def test_an_ephemeral_run_offers_no_tools_at_all() -> None:
    r = await _drive(
        _Wire(Reply([text("Explained.")])),
        run_input(options={"ephemeral": True, "skills": [{"id": "webSearch"}]}),
        tools=toolset(tool("webSearch")),
    )
    assert "tools" not in r.request()
    assert isinstance(r.result.outcome, Succeeded)


async def test_max_steps_fails_the_run() -> None:
    r = await _drive(
        _Wire(Reply([call("c1", "webSearch")]), Reply([call("c2", "webSearch")])),
        run_input(options={"maxSteps": 2}),
        tools=toolset(tool("webSearch")),
    )
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "max_steps"
    assert _balanced(r.events)
    assert len(r.wire.requests) == 2


async def test_a_provider_error_fails_the_run_with_its_category() -> None:
    r = await _drive(_Wire(Reply(status=429)), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "rate_limit"
    assert _balanced(r.events)


async def test_a_stream_cut_before_its_stop_reason_fails_the_run() -> None:
    r = await _drive(_Wire(Reply([text("Half an ans")], cut=True)), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "upstream"
    assert "cut off" in out.message
    assert _balanced(r.events)


async def test_a_background_run_is_unsupported() -> None:
    r = await _drive(_Wire(), run_input(mode="background"))
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "unsupported"
    assert r.events == [] and r.wire.requests == []


async def test_no_provider_fails_the_run_unavailable() -> None:
    events: list[TaskEvent] = []

    async def sink(e: TaskEvent) -> None:
        events.append(e)

    h = build_deep_harness(
        Settings(), client_factory=lambda _t: None, hooks=_hooks(), suggestions=False
    )
    result = await h.run(run_input(), RunEmitter(run_id="r", sink=sink), asyncio.Event())
    assert isinstance(result.outcome, Failed) and result.outcome.code == "unavailable"


# --- cancel ------------------------------------------------------------------------------------------


async def test_cancel_mid_stream_returns_cancelled_promptly() -> None:
    wire = _Wire(Reply([text("Never finishes")], hang=True))
    cancel = asyncio.Event()

    async def stop() -> None:
        await wire.hanging.wait()
        await asyncio.sleep(0.05)
        cancel.set()

    stopper = asyncio.ensure_future(stop())
    r = await asyncio.wait_for(_drive(wire, run_input(), cancel=cancel), timeout=10)
    await stopper
    assert isinstance(r.result.outcome, Cancelled)
    assert _balanced(r.events) and r.kinds()[0] == "step_start"
    await asyncio.wait_for(wire.closed.wait(), timeout=5)  # the stream was abandoned


async def test_an_already_cancelled_run_calls_no_model() -> None:
    cancel = asyncio.Event()
    cancel.set()
    r = await _drive(_Wire(), run_input(), cancel=cancel)
    assert isinstance(r.result.outcome, Cancelled)
    assert r.wire.requests == [] and r.events == []


# --- approvals / askUser, resume from the checkpoint ---------------------------------------------------


async def _approval_run(delete: ToolDescriptor, *, echo: ToolDescriptor | None = None) -> _Run:
    blocks = [text("Deleting."), call("c-del", "deleteNote", q="n1")]
    if echo is not None:
        blocks.append(call("c-echo", "echo"))
    return await _drive(
        _Wire(Reply(blocks)),
        run_input(options={"requireApprovalFor": ["deleteNote"]}),
        tools=toolset(delete, *([echo] if echo else [])),
    )


async def test_an_approval_gate_pauses_the_run_with_its_state_in_the_checkpoint() -> None:
    delete, echo = tool("deleteNote"), tool("echo", result="ECHO")
    r = await _approval_run(delete, echo=echo)
    out = r.result.outcome
    assert isinstance(out, Interrupted)
    (pending,) = out.interrupts
    assert (pending.id, pending.request_kind, pending.tool) == ("c-del", "approval", "deleteNote")
    assert pending.args == {"q": "n1"}
    assert delete.calls == []  # type: ignore[attr-defined]
    # The step's other call ran before the pause, as on the native harness.
    assert echo.calls == [{}]  # type: ignore[attr-defined]
    assert r.kinds() == [
        "step_start",
        "token",
        "token",
        "tool_input",
        "tool_input",
        "tool_output",
        "step_end",
    ]
    cp = r.result.checkpoint
    assert cp is not None and cp["harness"] == HARNESS_NAME
    assert cp["pending"] == [
        {"toolCallId": "c-del", "toolName": "deleteNote", "args": {"q": "n1"}, "client": False}
    ]
    assert cp["taintedBy"] == "echo"
    assert json.loads(json.dumps(cp)) == cp  # plain JSON


async def test_approved_resume_runs_the_tool_from_the_checkpoint_and_finishes() -> None:
    delete, echo = tool("deleteNote", result="DELETED"), tool("echo", result="ECHO")
    r1 = await _approval_run(delete, echo=echo)
    applied: list[str] = []
    r2 = await _resume(
        r1,
        _Wire(Reply([text("Done.")])),
        (ResumeAnswer("c-del", "resolved", {"approved": True, "args": {"q": "n2"}}),),
        tools=toolset(delete, echo),
        options={"requireApprovalFor": ["deleteNote"]},
        applied=applied,
    )
    assert applied == ["applied"]
    assert delete.calls == [{"q": "n2"}]  # type: ignore[attr-defined]
    assert echo.calls == [{}]  # type: ignore[attr-defined] — not run again
    assert r2.kinds() == [
        "step_start",
        "tool_output",
        "step_end",
        "step_start",
        "token",
        "token",
        "step_end",
    ]
    # The model sees the whole turn from the checkpoint, answered in call order.
    msgs = r2.request()["messages"]
    assert msgs[0] == {"role": "user", "content": "hi"}
    assert [b["type"] for b in msgs[1]["content"]] == ["text", "tool_use", "tool_use"]
    assert [(b["tool_use_id"], b["content"]) for b in msgs[2]["content"]] == [
        ("c-del", "DELETED"),
        ("c-echo", "ECHO"),
    ]
    out = r2.result.outcome
    assert isinstance(out, Succeeded) and out.result.text == "Done."
    assert out.result.memory_tainted  # echo ran in run 1


async def test_rejected_resume_tells_the_model_and_runs_nothing() -> None:
    delete = tool("deleteNote")
    r1 = await _approval_run(delete)
    r2 = await _resume(
        r1,
        _Wire(Reply([text("Kept it.")])),
        (ResumeAnswer("c-del", "resolved", {"approved": False}),),
        tools=toolset(delete),
        options={"requireApprovalFor": ["deleteNote"]},
    )
    assert delete.calls == []  # type: ignore[attr-defined]
    assert r2.request()["messages"][-1]["content"] == [
        {
            "type": "tool_result",
            "content": DECLINED_APPROVAL,
            "tool_use_id": "c-del",
            "is_error": False,
        }
    ]
    out = r2.result.outcome
    assert isinstance(out, Succeeded) and not out.result.memory_tainted


async def test_ask_user_pauses_and_the_answer_becomes_the_result() -> None:
    r1 = await _drive(
        _Wire(
            Reply([call("c-ask", "askUser", prompt="Which?", options=[{"id": "a", "label": "A"}])])
        ),
        run_input(),
    )
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted)
    (pending,) = out1.interrupts
    assert (pending.id, pending.request_kind, pending.prompt) == ("c-ask", "choice", "Which?")
    r2 = await _resume(
        r1,
        _Wire(Reply([text("Going with A.")])),
        (ResumeAnswer("c-ask", "resolved", {"selection": ["a"]}),),
    )
    tout = next(e for e in r2.events if isinstance(e, ToolOutputEvent))
    assert (tout.tool_call_id, tout.summary) == ("c-ask", "User selected: a")
    assert r2.request()["messages"][-1]["content"][0]["content"] == "User selected: a"
    assert isinstance(r2.result.outcome, Succeeded)


async def test_a_client_tool_pauses_and_its_answer_is_the_result() -> None:
    client_tools = ({"name": "pickFile", "description": "Pick a file"},)
    r1 = await _drive(_Wire(Reply([call("c-pick", "pickFile")])), run_input(tools=client_tools))
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted) and out1.interrupts[0].request_kind == "input"
    assert r1.result.checkpoint is not None
    assert r1.result.checkpoint["pending"][0]["client"] is True  # type: ignore[index]
    r2 = await _resume(
        r1,
        _Wire(Reply([text("Got it.")])),
        (ResumeAnswer("c-pick", "resolved", {"value": "report.pdf"}),),
        tools=None,
    )
    assert r2.request()["messages"][-1]["content"][0]["content"] == "report.pdf"


async def test_parallel_gated_calls_are_one_interrupt_answered_in_order() -> None:
    delete, search = tool("deleteNote", result="DELETED"), tool("webSearch", result="FOUND")
    tools = toolset(delete, search)
    options = {"requireApprovalFor": ["deleteNote"]}
    r1 = await _drive(
        _Wire(
            Reply(
                [
                    call("c-ask", "askUser", prompt="Name?"),
                    call("c-free", "webSearch", q="x"),
                    call("c-del", "deleteNote", q="n1"),
                ]
            )
        ),
        run_input(options=options),
        tools=tools,
    )
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted)
    assert [(i.id, i.request_kind) for i in out1.interrupts] == [
        ("c-ask", "input"),
        ("c-del", "approval"),
    ]
    assert search.calls == [{"q": "x"}] and delete.calls == []  # type: ignore[attr-defined]
    r2 = await _resume(
        r1,
        _Wire(Reply([text("All set.")])),
        (
            ResumeAnswer("c-del", "resolved", {"approved": True}),
            ResumeAnswer("c-ask", "resolved", {"value": "Ada"}),
        ),
        tools=tools,
        options=options,
    )
    assert delete.calls == [{"q": "n1"}] and search.calls == [{"q": "x"}]  # type: ignore[attr-defined]
    results = r2.request()["messages"][-1]["content"]
    assert [(b["tool_use_id"], b["content"]) for b in results] == [
        ("c-ask", "Ada"),
        ("c-free", "FOUND"),
        ("c-del", "DELETED"),
    ]
    assert isinstance(r2.result.outcome, Succeeded)


async def test_a_resume_can_pause_again_and_carries_the_whole_turn() -> None:
    delete = tool("deleteNote", result="DELETED")
    tools = toolset(delete)
    options = {"requireApprovalFor": ["deleteNote"]}
    r1 = await _drive(
        _Wire(Reply([call("c-ask", "askUser", prompt="Which?")])),
        run_input(options=options),
        tools=tools,
    )
    r2 = await _resume(
        r1,
        _Wire(Reply([call("c-del", "deleteNote", q="n1")])),
        (ResumeAnswer("c-ask", "resolved", {"value": "n1"}),),
        tools=tools,
        options=options,
    )
    assert isinstance(r2.result.outcome, Interrupted)
    r3 = await _drive(
        _Wire(Reply([text("Deleted n1.")])),
        run_input(
            run_id="run-3",
            options=options,
            resume=(ResumeAnswer("c-del", "resolved", {"approved": True}),),
            previous_run_id="run-2",
            previous_checkpoint=_stored(r2.result.checkpoint),
        ),
        tools=tools,
    )
    msgs = r3.request()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant", "user"]
    assert msgs[2]["content"][0]["content"] == "n1"
    assert msgs[4]["content"][0]["content"] == "DELETED"
    assert isinstance(r3.result.outcome, Succeeded)


async def test_a_resume_without_a_checkpoint_fails_invalid_state() -> None:
    r = await _drive(
        _Wire(),
        run_input(resume=(ResumeAnswer("c-ask", "resolved", {"value": "x"}),), previous_run_id="r"),
    )
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "invalid_state"
    assert r.wire.requests == []


async def test_a_resume_that_cannot_apply_its_answers_runs_nothing() -> None:
    delete = tool("deleteNote")
    r1 = await _approval_run(delete)

    async def already_ended() -> bool:
        return False

    r2 = await _drive(
        _Wire(),
        run_input(
            run_id="run-2",
            options={"requireApprovalFor": ["deleteNote"]},
            resume=(ResumeAnswer("c-del", "resolved", {"approved": True}),),
            previous_run_id="run-1",
            previous_checkpoint=_stored(r1.result.checkpoint),
            apply_answers=already_ended,
        ),
        tools=toolset(delete),
    )
    assert isinstance(r2.result.outcome, Cancelled)
    assert delete.calls == []  # type: ignore[attr-defined]


async def test_a_checkpoint_over_the_cap_fails_the_run() -> None:
    r = await _drive(
        _Wire(Reply([text("x" * 4000), call("c-ask", "askUser", prompt="Which?")])),
        run_input(),
        max_bytes=2048,
    )
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "checkpoint_too_large"
    assert r.result.checkpoint is None
    assert _balanced(r.events)


async def test_the_exported_thread_restores_to_the_same_state() -> None:
    r = await _approval_run(tool("deleteNote"))
    cp = _stored(r.result.checkpoint)
    restored = RunSaver.restore(cp["graph"])
    assert restored is not None
    saver, thread = restored
    assert saver.export_thread(thread) == cp["graph"]
    assert checkpoint_size(cp) < 20_000
    assert RunSaver.restore({"thread": "t", "storage": [["bad"]]}) is None


# --- under the stub ----------------------------------------------------------------------------


async def test_the_stub_client_answers_without_a_model() -> None:
    events: list[TaskEvent] = []

    async def sink(e: TaskEvent) -> None:
        events.append(e)

    h = build_deep_harness(
        Settings(RUNS_STUB_HARNESS=True), client_factory=stub_client_factory(), hooks=_hooks()
    )
    result = await h.run(
        run_input([user("hello")]), RunEmitter(run_id="r", sink=sink), asyncio.Event()
    )
    out = result.outcome
    assert isinstance(out, Succeeded) and out.result.text == "Deep stub reply to: hello"


@pytest.mark.parametrize("stub", [True, False])
def test_build_defaults(stub: bool) -> None:
    h = build_deep_harness(Settings(RUNS_STUB_HARNESS=stub))
    assert h.name == HARNESS_NAME


async def test_a_paused_call_stays_gated_when_the_resume_drops_its_approval() -> None:
    delete = tool("deleteNote")
    r1 = await _approval_run(delete)
    r2 = await _resume(
        r1,
        _Wire(Reply([text("Kept it.")])),
        (ResumeAnswer("c-del", "cancelled"),),
        tools=toolset(delete),
        options={},  # no requireApprovalFor any more
    )
    assert delete.calls == []  # type: ignore[attr-defined]
    assert r2.request()["messages"][-1]["content"][0]["content"] == DECLINED_APPROVAL
