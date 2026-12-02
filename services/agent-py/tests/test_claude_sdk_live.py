"""The `claude-sdk` agent against the real Claude Code CLI and real models.

Skipped unless `CLAUDE_SDK_LIVE=1`. Keys come from the environment, or from
the dotenv file `CLAUDE_SDK_LIVE_ENV_FILE` names (e.g. agent-py's own
`.env`) — read here, never printed. Each case is a few short sessions on
`anthropic/claude-haiku-4.5` (and MiniMax when its keys are set): about
$0.01 for the file.

    CLAUDE_SDK_LIVE=1 CLAUDE_SDK_LIVE_ENV_FILE=.env uv run pytest tests/test_claude_sdk_live.py

`CLAUDE_SDK_RECORD=1` also rewrites the golden transcript fixture
(`fixtures/claude_sdk_checkpoint_two_pending.json`) from the two-pending
case — do it when the SDK pin moves, then rerun `test_claude_sdk_transcript.py`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_py.emitter import RunEmitter
from agent_py.events import TaskEvent
from agent_py.model_allowlist import get_model_allowlist
from agent_py.runs.claude_sdk_harness import build_claude_sdk_harness
from agent_py.runs.harness import CappedHarness, HarnessResult, ResumeAnswer, RunInput
from agent_py.runs.model import Cancelled, Interrupted, Succeeded
from agent_py.settings import get_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("CLAUDE_SDK_LIVE") != "1", reason="live: set CLAUDE_SDK_LIVE=1"
)

HAIKU = "anthropic/claude-haiku-4.5"
MINIMAX = "minimax/minimax-m3.1-flash"
FIXTURE = Path(__file__).parent / "fixtures" / "claude_sdk_checkpoint_two_pending.json"
_KEYS = ("ANTHROPIC_API_KEY", "MINIMAX_CN_API_KEY", "MINIMAX_CN_BASE_URL")


@pytest.fixture(autouse=True)
def live_keys(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    path = os.environ.get("CLAUDE_SDK_LIVE_ENV_FILE")
    if path:
        for line in Path(path).read_text().splitlines():
            m = re.match(r"^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and m.group(1) in _KEYS:
                monkeypatch.setenv(m.group(1), m.group(2).strip("'\""))
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("live: no ANTHROPIC_API_KEY")
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()
    yield
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()


FETCH = (
    "Use webFetch to fetch https://example.com, then tell me the page's title in one short line."
)
THREE = (
    "In ONE assistant message make three parallel tool calls: askUser with the prompt "
    "'Which city do you prefer?' (no options), pickColor with hint 'sky', and webFetch of "
    "https://example.com. After all three results, answer in one line: city, colour, page title."
)
PICKER = {
    "name": "pickColor",
    "description": "Ask the user's app for a colour.",
    "parameters": {"type": "object", "properties": {"hint": {"type": "string"}}},
}


def _input(prompt: str, model: str = HAIKU, **kw: Any) -> RunInput:
    options = {"model": model, "skills": [{"id": "webFetch"}], **kw.pop("options", {})}
    return RunInput(
        run_id=kw.pop("run_id", "run-1"),
        thread_id="t-live",
        mode="interactive",
        user_id=None,
        messages=({"id": "u1", "role": "user", "content": prompt},),
        options=options,
        client_key="127.0.0.1",
        **kw,
    )


async def _run(
    harness: CappedHarness, inp: RunInput, cancel: asyncio.Event | None = None
) -> tuple[HarnessResult, list[TaskEvent]]:
    events: list[TaskEvent] = []
    cancel = cancel or asyncio.Event()

    async def sink(e: TaskEvent) -> None:
        events.append(e)
        if (
            inp.options.get("cancelAfterTokens")
            and sum(1 for x in events if x.kind == "token") >= 10
        ):
            cancel.set()

    result = await harness.run(inp, RunEmitter(run_id=inp.run_id, sink=sink), cancel)
    return result, events


def _text(events: list[TaskEvent]) -> str:
    return "".join(e.text for e in events if e.kind == "token" and e.channel == "text")  # type: ignore[attr-defined]


def _harness(tmp_path: Path) -> CappedHarness:
    return build_claude_sdk_harness(get_settings(), temp_root=tmp_path, suggestions=False)


async def _pause_resume(
    tmp_path: Path, prompt: str, approve: bool, *, model: str = HAIKU, **kw: Any
) -> tuple[HarnessResult, list[TaskEvent], HarnessResult, list[TaskEvent]]:
    h = _harness(tmp_path)
    r1, e1 = await _run(h, _input(prompt, model, **kw))
    assert isinstance(r1.outcome, Interrupted), r1.outcome
    answers = tuple(
        ResumeAnswer(i.id, "resolved", {"approved": approve})
        if i.request_kind == "approval"
        else ResumeAnswer(
            i.id, "resolved", {"value": "blue" if i.tool == "pickColor" else "Lisbon"}
        )
        for i in r1.outcome.interrupts
    )
    r2, e2 = await _run(
        h,
        _input(
            prompt,
            model,
            run_id="run-2",
            resume=answers,
            previous_run_id="run-1",
            previous_checkpoint=r1.checkpoint,
            **kw,
        ),
    )
    assert not list(tmp_path.iterdir())  # every run's temp dir is gone
    return r1, e1, r2, e2


async def test_text_and_a_web_tool(tmp_path: Path) -> None:
    r, events = await _run(_harness(tmp_path), _input(FETCH))
    assert isinstance(r.outcome, Succeeded), r.outcome
    outs = [e for e in events if e.kind == "tool_output"]
    assert [o.tool_name for o in outs] == ["webFetch"]  # type: ignore[attr-defined]
    assert "example domain" in _text(events).lower()


@pytest.mark.parametrize("model", [HAIKU, MINIMAX])
async def test_an_approved_approval_resumes(tmp_path: Path, model: str) -> None:
    if model == MINIMAX and not os.environ.get("MINIMAX_CN_API_KEY"):
        pytest.skip("live: no MiniMax key")
    _r1, _e1, r2, e2 = await _pause_resume(
        tmp_path, FETCH, True, model=model, options={"requireApprovalFor": ["webFetch"]}
    )
    assert isinstance(r2.outcome, Succeeded), r2.outcome
    outs = [e for e in e2 if e.kind == "tool_output"]
    assert len(outs) == 1 and "Example Domain" in outs[0].summary  # type: ignore[attr-defined]
    assert not [e for e in e2 if e.kind == "tool_input"]  # not called again
    assert "example domain" in _text(e2).lower()


async def test_a_rejected_approval_resumes(tmp_path: Path) -> None:
    _r1, _e1, r2, e2 = await _pause_resume(
        tmp_path, FETCH, False, options={"requireApprovalFor": ["webFetch"]}
    )
    assert isinstance(r2.outcome, Succeeded), r2.outcome
    outs = [e for e in e2 if e.kind == "tool_output"]
    assert [o.summary for o in outs] == ["Declined by the user"]  # type: ignore[attr-defined]
    assert "example domain" not in _text(e2).lower()


async def test_two_pending_calls_resume_exactly(tmp_path: Path) -> None:
    """H23 against the pinned CLI: the transcript edit loses no answer."""
    r1, _e1, r2, e2 = await _pause_resume(tmp_path, THREE, True, tools=(PICKER,))
    assert isinstance(r1.outcome, Interrupted)
    assert len(r1.outcome.interrupts) == 2
    assert isinstance(r2.outcome, Succeeded), r2.outcome
    assert not [e for e in e2 if e.kind == "tool_input"]  # nothing asked again
    text = _text(e2).lower()
    assert "lisbon" in text and "blue" in text
    if os.environ.get("CLAUDE_SDK_RECORD") == "1":
        _record(r1.checkpoint or {}, tmp_path)


async def test_the_recorded_transcript_resumes_on_the_pinned_cli(tmp_path: Path) -> None:
    """The golden fixture, resumed by the real CLI (the exact path)."""
    checkpoint = json.loads(FIXTURE.read_text())["checkpoint"]
    ids = [p["toolCallId"] for p in checkpoint["pending"]]
    r, events = await _run(
        _harness(tmp_path),
        _input(
            THREE,
            run_id="run-2",
            tools=(PICKER,),
            resume=(
                ResumeAnswer(ids[0], "resolved", {"value": "Lisbon"}),
                ResumeAnswer(ids[1], "resolved", {"value": "blue"}),
            ),
            previous_run_id="run-1",
            previous_checkpoint=checkpoint,
        ),
    )
    assert isinstance(r.outcome, Succeeded), r.outcome
    assert not [e for e in events if e.kind == "tool_input"]
    text = _text(events).lower()
    assert "lisbon" in text and "blue" in text


async def test_cancel_interrupts_the_session(tmp_path: Path) -> None:
    r, _events = await _run(
        _harness(tmp_path),
        _input(
            "Write a 600-word story about a lighthouse keeper. No tools.",
            options={"cancelAfterTokens": True},
        ),
    )
    assert isinstance(r.outcome, Cancelled), r.outcome
    assert not list(tmp_path.iterdir())


def _record(checkpoint: dict[str, object], tmp_path: Path) -> None:
    raw = json.dumps(checkpoint)
    root = re.escape(str(tmp_path))
    raw = re.sub(root + r"/agent-py-claude-sdk-[a-z0-9_]+", "/tmp/agent-py-claude-sdk-fixture", raw)
    raw = re.sub(
        r"-[^\"]*?-agent-py-claude-sdk-[a-z0-9_]+-cwd", "-tmp-agent-py-claude-sdk-fixture-cwd", raw
    )
    FIXTURE.write_text(
        json.dumps(
            {
                "_comment": json.loads(FIXTURE.read_text())["_comment"],
                "checkpoint": json.loads(raw),
            },
            indent=1,
        )
    )
