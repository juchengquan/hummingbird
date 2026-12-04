"""Harness trials wave 6 — the `claude-sdk` agent (`runs/claude_sdk_harness.py`).

The CLI session is faked at the adapter's seam (`SessionFactory`,
`tests/claude_sdk_fakes.py`): no subprocess, no network. The live checks
against the real CLI are `test_claude_sdk_live.py` (`CLAUDE_SDK_LIVE=1`).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_py.emitter import RunEmitter
from agent_py.events import TaskEvent
from agent_py.model_allowlist import get_model_allowlist
from agent_py.model_routes import Provider
from agent_py.runs.claude_sdk_harness import (
    HARNESS_NAME,
    ClaudeSdkHarness,
    DictSessionStore,
    SessionSpec,
    build_claude_sdk_harness,
    build_options,
    prompt_blocks,
    session_env,
)
from agent_py.runs.harness import CappedHarness, HarnessResult, ResumeAnswer, RunInput
from agent_py.runs.harness_hooks import DEFAULT_HOOKS
from agent_py.runs.hook_types import TURN_CONTENT_KEY, HarnessHooks, Toolset
from agent_py.runs.model import Cancelled, Failed, Interrupted, Succeeded
from agent_py.runs.native_harness import DECLINED_APPROVAL
from agent_py.settings import Settings, get_settings
from agent_py.tools.ask_user import build_ask_user_tool
from agent_py.tools.registry import ToolDescriptor, ToolInvocationResult
from agent_py.tools.render_ui import build_render_ui_tool

from .claude_sdk_fakes import FakeCli, Script, Turn

MODEL = "anthropic/claude-haiku-4.5"


@pytest.fixture(autouse=True)
def anthropic_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A configured provider for the catalog model (no call is made)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-provider")
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()
    yield
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()


# --- tools, inputs, the driver -----------------------------------------------------------


def tool(
    name: str, *, result: str | None = None, images: tuple[dict[str, object], ...] = ()
) -> ToolDescriptor:
    calls: list[dict[str, Any]] = []

    async def execute(args: dict[str, Any]) -> ToolInvocationResult:
        calls.append(args)
        return ToolInvocationResult(
            text=result or f"{name} full result", summary=f"{name} ok", images=images
        )

    d = ToolDescriptor(
        name=name, description=name, input_schema={"type": "object"}, execute=execute
    )
    object.__setattr__(d, "calls", calls)
    return d


def toolset(*tools: ToolDescriptor, gated: frozenset[str] = frozenset()) -> Any:
    async def build(_ri: RunInput) -> Toolset:
        return Toolset(
            tools={t.name: t for t in (*tools, build_ask_user_tool(), build_render_ui_tool())},
            gated=gated,
        )

    return build


def user(content: Any, mid: str = "u1") -> dict[str, Any]:
    return {"id": mid, "role": "user", "content": content}


def run_input(
    messages: list[dict[str, Any]] | None = None,
    *,
    run_id: str = "run-1",
    options: dict[str, Any] | None = None,
    **kw: Any,
) -> RunInput:
    return RunInput(
        run_id=run_id,
        thread_id="thread-1",
        mode=kw.pop("mode", "interactive"),
        user_id=None,
        messages=tuple(messages or [user("hi")]),
        options={"model": MODEL, **(options or {})},
        **kw,
    )


class Ran:
    def __init__(self, result: HarnessResult, events: list[TaskEvent]) -> None:
        self.result = result
        self.events = events

    def kinds(self) -> list[str]:
        out: list[str] = []
        for e in self.events:
            if e.kind == "token" and out and out[-1] == "token":
                continue
            out.append(e.kind)
        return out

    def text(self) -> str:
        return "".join(e.text for e in self.events if e.kind == "token" and e.channel == "text")  # type: ignore[attr-defined]

    def of(self, kind: str) -> list[Any]:
        return [e for e in self.events if e.kind == kind]


def harness(
    cli: FakeCli,
    tmp_path: Path,
    *,
    tools: Any = None,
    hooks: HarnessHooks = DEFAULT_HOOKS,
    max_bytes: int = 10_485_760,
) -> ClaudeSdkHarness:
    return ClaudeSdkHarness(
        session_factory=cli,
        hooks=hooks,
        pool_provider=lambda: None,
        checkpoint_max_bytes=max_bytes,
        suggestions=False,
        temp_root=tmp_path,
        build_tools=tools or toolset(),
    )


async def drive(
    h: ClaudeSdkHarness | CappedHarness,
    inp: RunInput,
    *,
    cancel: asyncio.Event | None = None,
    on_event: Callable[[TaskEvent, asyncio.Event], None] | None = None,
) -> Ran:
    events: list[TaskEvent] = []
    cancel = cancel or asyncio.Event()

    async def sink(e: TaskEvent) -> None:
        events.append(e)
        if on_event is not None:
            on_event(e, cancel)

    result = await h.run(inp, RunEmitter(run_id=inp.run_id, sink=sink), cancel)
    return Ran(result, events)


def balanced(events: list[TaskEvent]) -> bool:
    depth = 0
    for e in events:
        depth += {"step_start": 1, "step_end": -1}.get(e.kind, 0)
        if depth not in (0, 1):
            return False
    return depth == 0


# --- text, tools ------------------------------------------------------------------------------


async def test_text_streams_as_tokens_in_one_step(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(text="Hello there")]))
    r = await drive(harness(cli, tmp_path), run_input([user("hi")]))
    assert isinstance(r.result.outcome, Succeeded)
    assert r.result.outcome.result.text == "Hello there "
    assert r.kinds() == ["step_start", "token", "step_end"]
    assert r.text() == "Hello there "
    assert r.result.outcome.usage[0].input_tokens == 10
    # The prompt is the user's message; a run's temp dir is gone afterwards.
    assert cli.sessions[0].prompt == [{"type": "text", "text": "hi"}]
    assert cli.sessions[0].disconnected
    assert not list(tmp_path.iterdir())


async def test_text_is_emitted_as_the_cli_streams_it(tmp_path: Path) -> None:
    """Each `text_delta` reaches the emitter when the CLI sends it, not
    once the model call ends (harness trials wave 8: the `claude-sdk`
    agent's text reached the chat in one burst)."""
    cli = FakeCli(Script([Turn(text="Hello there", gap=0.15)]))
    events: list[TaskEvent] = []

    async def sink(e: TaskEvent) -> None:
        events.append(e)
        if e.kind == "token":
            cli.sessions[0].timeline.append(f"token {e.text}")  # type: ignore[attr-defined]

    h = harness(cli, tmp_path)
    inp = run_input([user("hi")])
    result = await h.run(inp, RunEmitter(run_id=inp.run_id, sink=sink), asyncio.Event())
    assert isinstance(result.outcome, Succeeded)
    assert cli.sessions[0].timeline == [
        "sent Hello ",
        "token Hello ",
        "sent there ",
        "token there ",
    ]


async def test_thinking_follows_the_reasoning_effort(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(text="ok")]), Script([Turn(thinking="hmm", text="ok")]))
    h = harness(cli, tmp_path)
    await drive(h, run_input())
    r = await drive(h, run_input(options={"reasoningEffort": "low"}))
    assert cli.sessions[0].spec.thinking == {"type": "disabled"}
    assert cli.sessions[1].spec.thinking == {
        "type": "enabled",
        "budget_tokens": 2048,
        "display": "summarized",
    }
    assert [e.text for e in r.of("token") if e.channel == "reasoning"] == ["hmm"]


async def test_a_tool_call_runs_our_tool_and_emits_its_output_and_parts(tmp_path: Path) -> None:
    img = {"url": "https://example.com/i.png", "mimeType": "image/png"}
    fetch = tool("webFetch", result="PAGE", images=(img,))
    cli = FakeCli(
        Script(
            [
                Turn(text="Fetching.", calls=[("c1", "webFetch", {"url": "https://x"})]),
                Turn(text="Done."),
            ]
        )
    )
    r = await drive(harness(cli, tmp_path, tools=toolset(fetch)), run_input())
    assert fetch.calls == [{"url": "https://x"}]  # type: ignore[attr-defined]
    assert r.kinds() == [
        "step_start",
        "token",
        "tool_input",
        "tool_output",
        "tool_image",
        "step_end",
        "step_start",
        "token",
        "step_end",
    ]
    out = r.of("tool_output")[0]
    assert (out.tool_call_id, out.tool_name, out.output) == ("c1", "webFetch", "PAGE")
    assert cli.sessions[0].tool_results["c1"] == {
        "content": [{"type": "text", "text": "PAGE"}],
        "is_error": False,
    }
    assert isinstance(r.result.outcome, Succeeded)
    assert r.result.outcome.result.memory_tainted  # an untrusted tool ran
    assert balanced(r.events)


async def test_parallel_calls_each_get_their_own_output(tmp_path: Path) -> None:
    a, b = tool("webFetch", result="A"), tool("webSearch", result="B")
    cli = FakeCli(
        Script(
            [
                Turn(calls=[("c1", "webFetch", {"url": "u"}), ("c2", "webSearch", {"q": "s"})]),
                Turn(text="Both."),
            ]
        )
    )
    r = await drive(harness(cli, tmp_path, tools=toolset(a, b)), run_input())
    outs = {o.tool_call_id: o.output for o in r.of("tool_output")}
    assert outs == {"c1": "A", "c2": "B"}
    # Every tool_input precedes its tool_output.
    order = [(e.kind, e.tool_call_id) for e in r.events if e.kind in ("tool_input", "tool_output")]
    for cid in ("c1", "c2"):
        assert order.index(("tool_input", cid)) < order.index(("tool_output", cid))


async def test_a_call_is_matched_by_name_when_its_args_differ(tmp_path: Path) -> None:
    fetch = tool("webFetch", result="PAGE")
    cli = FakeCli(
        Script([Turn(calls=[("c1", "webFetch", {"n": 1})]), Turn(text="ok")], float_args=True)
    )
    r = await drive(harness(cli, tmp_path, tools=toolset(fetch)), run_input())
    assert [(e.kind, e.tool_call_id) for e in r.events if e.kind.startswith("tool_")] == [
        ("tool_input", "c1"),
        ("tool_output", "c1"),
    ]


# --- the lockdown, the env ---------------------------------------------------------------------


async def test_the_session_is_locked_down(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(text="ok")]))
    await drive(
        harness(cli, tmp_path, tools=toolset(tool("webFetch"))),
        run_input(options={"maxSteps": 7}),
    )
    spec = cli.sessions[0].spec
    options = build_options(spec)
    assert options.tools == []  # no built-in tool
    assert options.setting_sources == []  # no settings / CLAUDE.md discovery
    assert options.skills == []
    assert options.plugins == []
    assert options.strict_mcp_config is True
    assert list(options.mcp_servers) == ["hb"]
    assert options.include_partial_messages is True
    assert options.max_turns == 7
    assert options.thinking == {"type": "disabled"}
    assert options.model == "claude-haiku-4-5"
    # Never gated tools only; gated ones wait on the hook's decision.
    assert options.allowed_tools == ["mcp__hb__webFetch"]
    assert {t.name for t in spec.tools} == {"webFetch", "askUser", "renderUI"}
    # Per-run temp dirs.
    assert spec.cwd.parent.parent == tmp_path
    env = spec.env
    assert env["CLAUDE_CONFIG_DIR"] == str(spec.cwd.parent / "config")
    assert env["HOME"] == str(spec.cwd.parent)
    for switch in (
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "DISABLE_TELEMETRY",
    ):
        assert env[switch] == "1"


def _effective(env: dict[str, str], host: dict[str, str]) -> dict[str, str]:
    """What the CLI sees: the SDK merges `options.env` over the parent's."""
    return {**{k: v for k, v in host.items() if k != "CLAUDECODE"}, **env}


HOST = {
    "PATH": "/usr/bin",
    "ANTHROPIC_API_KEY": "sk-host-anthropic",
    "ANTHROPIC_AUTH_TOKEN": "host-token",
    "ANTHROPIC_BASE_URL": "https://host.example",
    "CLAUDE_CODE_OAUTH_TOKEN": "host-oauth",
    "OPENROUTER_API_KEY": "host-openrouter",
    "SUPABASE_JWT_SECRET": "host-jwt",
    "MCP_ENCRYPTION_KEY": "host-mcp",
    "AWS_SECRET_ACCESS_KEY": "host-aws",
}


@pytest.mark.parametrize(
    ("provider", "key_var", "base"),
    [
        (
            Provider("anthropic", "https://api.anthropic.com", api_key="sk-run"),
            "ANTHROPIC_API_KEY",
            "https://api.anthropic.com",
        ),
        (
            Provider("gateway", "https://ai-gateway.vercel.sh", auth_token="sk-run"),
            "ANTHROPIC_AUTH_TOKEN",
            "https://ai-gateway.vercel.sh",
        ),
        (
            Provider("minimax-cn", "https://api.minimaxi.com/anthropic", api_key="sk-run"),
            "ANTHROPIC_AUTH_TOKEN",
            "https://api.minimaxi.com/anthropic",
        ),
        (
            Provider("openrouter", "https://openrouter.ai/api/v1", auth_token="sk-run"),
            "ANTHROPIC_AUTH_TOKEN",
            "https://openrouter.ai/api",
        ),
    ],
)
def test_the_session_env_carries_only_the_runs_provider_credential(
    tmp_path: Path, provider: Provider, key_var: str, base: str
) -> None:
    env = session_env(
        root=tmp_path, config_dir=tmp_path / "c", provider=provider, api_id="m-1", host_env=HOST
    )
    seen = _effective(env, HOST)
    host_secrets = {v for k, v in HOST.items() if k != "PATH"}
    assert not host_secrets & set(seen.values())
    assert seen[key_var] == "sk-run"
    other = "ANTHROPIC_AUTH_TOKEN" if key_var == "ANTHROPIC_API_KEY" else "ANTHROPIC_API_KEY"
    assert seen[other] == ""
    assert seen["ANTHROPIC_BASE_URL"] == base
    assert seen["CLAUDE_CODE_OAUTH_TOKEN"] == ""
    assert seen["PATH"] == "/usr/bin"
    assert seen["ANTHROPIC_MODEL"] == seen["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "m-1"


async def test_a_run_without_a_provider_fails_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "")
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()
    r = await drive(harness(FakeCli(), tmp_path), run_input())
    assert isinstance(r.result.outcome, Failed) and r.result.outcome.code == "unavailable"


# --- the input -------------------------------------------------------------------------------


def test_the_prompt_renders_the_history_and_keeps_media() -> None:
    image = {
        "type": "image",
        "source": {"type": "data", "value": "iVBORw0KGgo=", "mimeType": "image/png"},
    }
    blocks = prompt_blocks(
        [
            user([{"type": "text", "text": "What is this?"}, image], "u0"),
            {"id": "a0", "role": "assistant", "content": "A cat."},
            user([{"type": "text", "text": "And this?"}, image], "u1"),
        ]
    )
    kinds = [b["type"] for b in blocks]
    # The earlier image stays a block inside the rendered history.
    assert kinds == ["text", "text", "image", "text", "text", "text", "image"]
    assert blocks[0] == {"type": "text", "text": "<conversation_so_far>"}
    assert "User: What is this?" in blocks[1]["text"]
    assert "Assistant: A cat." in blocks[3]["text"]
    assert blocks[4]["text"].strip() == "</conversation_so_far>"
    assert blocks[5] == {"type": "text", "text": "And this?"}


async def test_an_unsupported_part_fails_the_run_clearly(tmp_path: Path) -> None:
    def section(_ri: Any, _o: Any, ctx: Any) -> None:
        ctx.scratch[TURN_CONTENT_KEY] = [{"type": "container_upload", "file_id": "f"}]

    hooks = HarnessHooks(
        prompt_sections=(section,),
        tool_contributors=(),
        taint_seeds=(),
        resolve_model=DEFAULT_HOOKS.resolve_model,
        post_success=DEFAULT_HOOKS.post_success,
    )
    r = await drive(harness(FakeCli(), tmp_path, hooks=hooks), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "unsupported"
    assert "container_upload" in out.message


async def test_a_background_run_is_unsupported(tmp_path: Path) -> None:
    r = await drive(harness(FakeCli(), tmp_path), run_input(mode="background"))
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "unsupported"


# --- interrupts and resume (H18, H23) --------------------------------------------------------------


def _answers(*pairs: tuple[str, str, Any]) -> tuple[ResumeAnswer, ...]:
    return tuple(ResumeAnswer(i, s, p) for i, s, p in pairs)  # type: ignore[arg-type]


async def _pause_then_resume(
    tmp_path: Path,
    first: list[Turn],
    second: list[Turn],
    answers: tuple[ResumeAnswer, ...],
    *,
    tools: tuple[ToolDescriptor, ...] = (),
    options: dict[str, Any] | None = None,
    client_tools: tuple[dict[str, Any], ...] = (),
    edit_checkpoint: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
) -> tuple[Ran, Ran, FakeCli]:
    cli = FakeCli(Script(first), Script(second))
    h = harness(cli, tmp_path, tools=toolset(*tools))
    r1 = await drive(h, run_input(options=options, tools=client_tools))
    assert isinstance(r1.result.outcome, Interrupted), r1.result.outcome
    checkpoint = r1.result.checkpoint
    if edit_checkpoint is not None:
        checkpoint = edit_checkpoint(json.loads(json.dumps(checkpoint)))
    r2 = await drive(
        h,
        run_input(
            [user("hi"), {"id": "a1", "role": "assistant", "content": "Working."}],
            run_id="run-2",
            options=options,
            tools=client_tools,
            resume=answers,
            previous_run_id="run-1",
            previous_checkpoint=checkpoint,
        ),
    )
    return r1, r2, cli


async def test_an_approval_pauses_and_an_approved_resume_runs_the_tool_once(tmp_path: Path) -> None:
    delete = tool("deleteNote", result="DELETED")
    echo = tool("echo", result="ECHO")
    r1, r2, cli = await _pause_then_resume(
        tmp_path,
        [
            Turn(
                text="Deleting.",
                calls=[("c-del", "deleteNote", {"id": "n1"}), ("c-echo", "echo", {})],
            )
        ],
        [Turn(text="Done.")],
        _answers(("c-del", "resolved", {"approved": True, "args": {"id": "n2"}})),
        tools=(delete, echo),
        options={"requireApprovalFor": ["deleteNote"]},
    )
    # Run 1: the ungated call of the batch ran; the gated one waits.
    assert echo.calls == [{}]  # type: ignore[attr-defined]
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted)
    (interrupt,) = out1.interrupts
    assert (interrupt.id, interrupt.request_kind, interrupt.tool) == (
        "c-del",
        "approval",
        "deleteNote",
    )
    assert interrupt.args == {"id": "n1"}
    assert balanced(r1.events)
    cp = r1.result.checkpoint
    assert cp is not None and cp["harness"] == HARNESS_NAME
    assert [p["toolCallId"] for p in cp["pending"]] == ["c-del"]  # type: ignore[index]
    # Run 2: the answer runs the tool (edited args) in a step of its own;
    # the CLI resumes the session and re-runs the deferred call, which gets
    # that result without the tool running again.
    assert delete.calls == [{"id": "n2"}]  # type: ignore[attr-defined]
    s2 = cli.sessions[1]
    assert s2.spec.resume == cp["sessionId"] and s2.prompt is None
    assert s2.rerun == "c-del" and s2.lost == []
    assert s2.tool_results["c-del"]["content"] == [{"type": "text", "text": "DELETED"}]
    assert r2.kinds() == [
        "step_start",
        "tool_output",
        "step_end",
        "step_start",
        "token",
        "step_end",
    ]
    out2 = r2.result.outcome
    assert isinstance(out2, Succeeded) and out2.result.text == "Done. "


async def test_a_rejected_approval_resume_tells_the_model_and_runs_nothing(tmp_path: Path) -> None:
    delete = tool("deleteNote")
    _, r2, cli = await _pause_then_resume(
        tmp_path,
        [Turn(calls=[("c-del", "deleteNote", {"id": "n1"})])],
        [Turn(text="Kept it.")],
        _answers(("c-del", "resolved", {"approved": False})),
        tools=(delete,),
        options={"requireApprovalFor": ["deleteNote"]},
    )
    assert delete.calls == []  # type: ignore[attr-defined]
    assert cli.sessions[1].tool_results["c-del"] == {
        "content": [{"type": "text", "text": DECLINED_APPROVAL}],
        "is_error": False,
    }
    assert r2.of("tool_output")[0].summary == "Declined by the user"
    assert isinstance(r2.result.outcome, Succeeded)


async def test_ask_user_pauses_and_the_answer_is_the_tools_result(tmp_path: Path) -> None:
    r1, r2, cli = await _pause_then_resume(
        tmp_path,
        [Turn(calls=[("c-ask", "askUser", {"prompt": "Which city?"})])],
        [Turn(text="Lisbon it is.")],
        _answers(("c-ask", "resolved", {"value": "Lisbon"})),
    )
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted)
    assert out1.interrupts[0].request_kind == "input"
    assert out1.interrupts[0].prompt == "Which city?"
    assert cli.sessions[1].tool_results["c-ask"]["content"][0]["text"] == "Lisbon"
    assert isinstance(r2.result.outcome, Succeeded)


async def test_two_gated_calls_resume_exactly_through_the_transcript(tmp_path: Path) -> None:
    fetch = tool("webFetch", result="PAGE")
    picker = {"name": "pickColor", "description": "d", "parameters": {"type": "object"}}
    r1, r2, cli = await _pause_then_resume(
        tmp_path,
        [
            Turn(
                calls=[
                    ("c-ask", "askUser", {"prompt": "City?"}),
                    ("c-pick", "pickColor", {"hint": "sky"}),
                    ("c-fetch", "webFetch", {"url": "u"}),
                ]
            )
        ],
        [Turn(text="Lisbon, blue, PAGE.")],
        _answers(
            ("c-ask", "resolved", {"value": "Lisbon"}), ("c-pick", "resolved", {"value": "blue"})
        ),
        tools=(fetch,),
        client_tools=(picker,),
    )
    out1 = r1.result.outcome
    assert isinstance(out1, Interrupted)
    assert [(i.id, i.request_kind) for i in out1.interrupts] == [
        ("c-ask", "input"),
        ("c-pick", "input"),
    ]
    s2 = cli.sessions[1]
    # Every pending call but the last was answered in the stored
    # transcript; the CLI re-ran the last; nothing was lost.
    assert s2.prompt is None and s2.lost == [] and s2.rerun == "c-pick"
    assert s2.tool_results["c-pick"]["content"][0]["text"] == "blue"
    resumed = s2.resumed_entries or []
    answered = [
        b
        for e in resumed
        if e["type"] == "user"
        for b in e["message"]["content"]
        if isinstance(b, dict) and b.get("type") == "tool_result"
    ]
    assert {b["tool_use_id"] for b in answered} == {"c-fetch", "c-ask"}
    assert [(o.tool_call_id, o.output) for o in r2.of("tool_output")] == [
        ("c-ask", "Lisbon"),
        ("c-pick", "blue"),
    ]
    assert isinstance(r2.result.outcome, Succeeded)


def _drop_deferrals(cp: dict[str, Any]) -> dict[str, Any]:
    cp["entries"] = [
        e for e in cp["entries"] if (e.get("attachment") or {}).get("type") != "hook_deferred_tool"
    ]
    return cp


async def test_an_unexpected_transcript_falls_back_to_answers_as_a_user_message(
    tmp_path: Path,
) -> None:
    _, r2, cli = await _pause_then_resume(
        tmp_path,
        [
            Turn(
                calls=[
                    ("c-ask", "askUser", {"prompt": "City?"}),
                    ("c-ask2", "askUser", {"prompt": "Colour?"}),
                ]
            )
        ],
        [Turn(text="Got both.")],
        _answers(
            ("c-ask", "resolved", {"value": "Lisbon"}), ("c-ask2", "resolved", {"value": "blue"})
        ),
        edit_checkpoint=_drop_deferrals,
    )
    s2 = cli.sessions[1]
    assert s2.spec.resume is not None  # the stored session, unedited
    prompt = s2.prompt or []
    assert len(prompt) == 1
    assert "[call c-ask]: Lisbon" in prompt[0]["text"]
    assert "[call c-ask2]: blue" in prompt[0]["text"]
    assert isinstance(r2.result.outcome, Succeeded)


async def test_a_resume_without_a_checkpoint_falls_back_to_the_browser_history(
    tmp_path: Path,
) -> None:
    cli = FakeCli(Script([Turn(text="Lisbon then.")]))
    h = harness(cli, tmp_path)
    history = [
        user("hi"),
        {
            "id": "a1",
            "role": "assistant",
            "toolCalls": [
                {
                    "id": "c-ask",
                    "type": "function",
                    "function": {"name": "askUser", "arguments": '{"prompt":"City?"}'},
                }
            ],
        },
    ]
    r = await drive(
        h,
        run_input(
            history,
            run_id="run-2",
            resume=_answers(("c-ask", "resolved", {"value": "Lisbon"})),
            previous_run_id="run-1",
        ),
    )
    s = cli.sessions[0]
    assert s.spec.resume is None
    text = " ".join(b.get("text", "") for b in s.prompt or [])
    assert "User: hi" in text and "askUser" in text and "[call c-ask]: Lisbon" in text
    assert isinstance(r.result.outcome, Succeeded)


async def test_apply_answers_is_recorded_before_any_answer_takes_effect(tmp_path: Path) -> None:
    delete = tool("deleteNote")
    order: list[str] = []

    async def apply() -> bool:
        order.append(f"applied:{len(delete.calls)}")  # type: ignore[attr-defined]
        return False  # the run was stopped meanwhile

    cli = FakeCli(Script([Turn(calls=[("c-del", "deleteNote", {})])]))
    h = harness(cli, tmp_path, tools=toolset(delete))
    opts = {"requireApprovalFor": ["deleteNote"]}
    r1 = await drive(h, run_input(options=opts))
    r2 = await drive(
        h,
        run_input(
            run_id="run-2",
            options=opts,
            resume=_answers(("c-del", "resolved", {"approved": True})),
            previous_run_id="run-1",
            previous_checkpoint=r1.result.checkpoint,
            apply_answers=apply,
        ),
    )
    assert order == ["applied:0"] and delete.calls == []  # type: ignore[attr-defined]
    assert isinstance(r2.result.outcome, Cancelled)


async def test_a_checkpoint_over_the_cap_fails_checkpoint_too_large(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(calls=[("c-ask", "askUser", {"prompt": "x" * 2000})])]))
    r = await drive(harness(cli, tmp_path, max_bytes=1000), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "checkpoint_too_large"
    assert r.result.checkpoint is None


# --- failures, cancel, the session cap --------------------------------------------------------------


async def test_cancel_interrupts_the_session(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(text="a long story that goes on", hang=True)]))

    def stop_after_tokens(e: TaskEvent, cancel: asyncio.Event) -> None:
        if e.kind == "token":
            cancel.set()

    r = await drive(harness(cli, tmp_path), run_input(), on_event=stop_after_tokens)
    assert isinstance(r.result.outcome, Cancelled)
    assert cli.sessions[0].interrupted and cli.sessions[0].disconnected
    assert balanced(r.events)


async def test_a_mirror_error_fails_the_run(tmp_path: Path) -> None:
    cli = FakeCli(Script([Turn(text="ok")], mirror_error=True))
    r = await drive(harness(cli, tmp_path), run_input())
    assert isinstance(r.result.outcome, Failed) and r.result.outcome.code == "unknown"


async def test_max_turns_fails_max_steps(tmp_path: Path) -> None:
    cli = FakeCli(
        Script([Turn(text="ok")], result={"subtype": "error_max_turns", "is_error": True})
    )
    r = await drive(harness(cli, tmp_path), run_input())
    assert isinstance(r.result.outcome, Failed) and r.result.outcome.code == "max_steps"


async def test_a_provider_error_is_mapped(tmp_path: Path) -> None:
    cli = FakeCli(
        Script([], result={"is_error": True, "api_error_status": 429, "result": "slow down"})
    )
    r = await drive(harness(cli, tmp_path), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and (out.code, out.message) == ("rate_limit", "slow down")


async def test_a_session_that_cannot_start_fails_unavailable(tmp_path: Path) -> None:
    cli = FakeCli(Script(connect_error=RuntimeError("no CLI")))
    r = await drive(harness(cli, tmp_path), run_input())
    out = r.result.outcome
    assert isinstance(out, Failed) and out.code == "unavailable" and "no CLI" in out.message
    assert not list(tmp_path.iterdir())


async def test_the_session_cap_refuses_past_its_limit(tmp_path: Path) -> None:
    gate = asyncio.Event()
    cli = FakeCli(Script([Turn(text="slow", hang=True)]))
    capped = CappedHarness(harness(cli, tmp_path), max_sessions=1)
    first = capped.reserve()
    assert first is not None and capped.reserve() is None
    # A run past the cap without a reservation fails `harness_busy`.
    r = await drive(capped, run_input())
    assert isinstance(r.result.outcome, Failed) and r.result.outcome.code == "harness_busy"
    first.release()
    first.release()  # twice is harmless
    assert capped.live == 0
    # A reserved run frees its slot when it ends.
    second = capped.reserve()
    assert second is not None
    cancel = asyncio.Event()
    task = asyncio.create_task(drive(second.harness, run_input(), cancel=cancel))  # type: ignore[arg-type]
    await asyncio.sleep(0.05)
    assert capped.live == 1
    cancel.set()
    gate.set()
    await task
    assert capped.live == 0


def test_the_factory_caps_sessions_from_the_settings(tmp_path: Path) -> None:
    built = build_claude_sdk_harness(
        Settings(CLAUDE_SDK_MAX_SESSIONS=2, RUNS_CHECKPOINT_MAX_BYTES=2048),
        session_factory=FakeCli(),
    )
    assert isinstance(built, CappedHarness) and built.max_sessions == 2
    # The one cap the `deep` agent reads too (settings.py, H19).
    assert built.inner._max_checkpoint == 2048  # type: ignore[attr-defined]
    assert built.name == HARNESS_NAME


def test_settings_defaults() -> None:
    s = Settings()
    assert s.CLAUDE_SDK_MAX_SESSIONS == 4
    assert s.RUNS_CHECKPOINT_MAX_BYTES == 10_485_760


async def test_the_session_store_dedups_by_uuid_and_round_trips() -> None:
    store = DictSessionStore()
    key = {"project_key": "/tmp/x", "session_id": "s1"}
    await store.append(key, [{"type": "user", "uuid": "a"}, {"type": "queue-operation"}])
    await store.append(key, [{"type": "user", "uuid": "a"}, {"type": "assistant", "uuid": "b"}])
    loaded = await store.load({"project_key": "/other/cwd", "session_id": "s1"})
    assert [e.get("uuid") for e in loaded or []] == ["a", None, "b"]
    assert await store.load({"project_key": "x", "session_id": "nope"}) is None


def test_session_spec_is_what_build_options_reads(tmp_path: Path) -> None:
    async def pre(_d: dict[str, Any], _i: str | None) -> dict[str, Any]:
        return {}

    spec = SessionSpec(
        model="m",
        system_prompt=None,
        tools=[],
        auto_allowed=[],
        pre_tool_use=pre,
        env={"A": "1"},
        cwd=tmp_path,
        max_turns=3,
        thinking={"type": "disabled"},
        store=DictSessionStore(),
        resume="sid",
    )
    options = build_options(spec)
    assert (options.resume, options.env, options.system_prompt) == ("sid", {"A": "1"}, None)
    assert options.session_store is spec.store
