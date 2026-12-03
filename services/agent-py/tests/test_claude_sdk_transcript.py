"""The golden edit-and-resume test (harness trials H23) — the Claude Code
CLI's transcript, as recorded from a real `claude-sdk` run against the
pinned SDK (`fixtures/claude_sdk_checkpoint_two_pending.json`: one batch
of `askUser` + the client tool `pickColor`, both deferred, + `webFetch`,
which ran).

Two layers: the pure transcript functions on the recording, and a resume
of it through the adapter, where the fake CLI does what the real one does
with a stored transcript (only the last deferred call re-runs; an earlier
one without a result is lost). Break the edit and both go red. The same
edit-and-resume against the real CLI is `test_claude_sdk_live.py`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_py.emitter import RunEmitter
from agent_py.events import TaskEvent
from agent_py.model_allowlist import get_model_allowlist
from agent_py.runs.claude_sdk_harness import ClaudeSdkHarness
from agent_py.runs.claude_sdk_transcript import (
    TranscriptAnswer,
    answer_deferred,
    deferred_calls,
    resumable,
)
from agent_py.runs.harness import ResumeAnswer, RunInput
from agent_py.runs.hook_types import Toolset
from agent_py.runs.model import Succeeded
from agent_py.settings import get_settings
from agent_py.tools.ask_user import build_ask_user_tool
from agent_py.tools.render_ui import build_render_ui_tool

from .claude_sdk_fakes import FakeCli, Script, Turn

FIXTURE = Path(__file__).parent / "fixtures" / "claude_sdk_checkpoint_two_pending.json"
ASK = "toolu_01SMDVd7r2J2EMiWDB7f8NAX"
PICK = "toolu_01V2RYGdYviaJiqe3jgvJ3as"
FETCH = "toolu_01AAydMnZMXLdjKaaXHAAyqH"


def _checkpoint() -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(FIXTURE.read_text())["checkpoint"]
    return raw


def _entries() -> list[dict[str, Any]]:
    return list(_checkpoint()["entries"])


def _results(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """tool_use id → the user entry holding its tool_result."""
    out: dict[str, dict[str, Any]] = {}
    for e in entries:
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "user" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    out[b["tool_use_id"]] = e
    return out


def test_the_recording_is_what_the_adapter_expects() -> None:
    cp = _checkpoint()
    assert cp["harness"] == "claude-sdk-v1"
    assert [p["toolCallId"] for p in cp["pending"]] == [ASK, PICK]
    entries = _entries()
    assert {e.get("version") for e in entries if "version" in e} == {"2.1.332"}
    # The CLI's full pending set, in order (`deferred_tool_use` names only the last).
    assert [(d.tool_use_id, d.tool_name) for d in deferred_calls(entries)] == [
        (ASK, "mcp__hb__askUser"),
        (PICK, "mcp__hb__pickColor"),
    ]
    assert FETCH in _results(entries)  # the ungated call ran
    assert resumable(entries, [ASK, PICK])


def test_resumable_refuses_a_transcript_that_is_not_as_expected() -> None:
    entries = _entries()
    assert not resumable(entries, [PICK, ASK])  # order
    assert not resumable(entries, [ASK])  # a pending call missing
    assert not resumable(entries, [])
    no_deferrals = [
        e for e in entries if (e.get("attachment") or {}).get("type") != "hook_deferred_tool"
    ]
    assert not resumable(no_deferrals, [ASK, PICK])
    no_uses = [e for e in entries if e.get("type") != "assistant"]
    assert not resumable(no_uses, [ASK, PICK])


def test_the_edit_answers_all_but_the_last_in_the_clis_own_shape() -> None:
    entries = _entries()
    edited = answer_deferred(entries, {ASK: TranscriptAnswer("Lisbon")})
    assert len(edited) == len(entries)
    # Only the last pending call is still deferred.
    assert [d.tool_use_id for d in deferred_calls(edited)] == [PICK]
    assert resumable(edited, [PICK])
    ours = _results(edited)[ASK]
    cli = _results(entries)[FETCH]  # a tool_result entry the CLI wrote itself
    # Every field we write is one the CLI writes on its own tool results…
    assert set(ours) <= set(cli) | {"isSidechain"}
    # …parented on the call's tool_use entry, as the CLI parents its own.
    uses = {
        b["id"]: e
        for e in entries
        if e.get("type") == "assistant"
        for b in e["message"]["content"]
        if b.get("type") == "tool_use"
    }
    assert ours["parentUuid"] == ours["sourceToolAssistantUUID"] == uses[ASK]["uuid"]
    assert cli["parentUuid"] == cli["sourceToolAssistantUUID"] == uses[FETCH]["uuid"]
    (block,) = ours["message"]["content"]
    (cli_block,) = cli["message"]["content"]
    assert set(block) <= set(cli_block)
    assert block == {
        "tool_use_id": ASK,
        "type": "tool_result",
        "content": [{"type": "text", "text": "Lisbon"}],
    }
    assert ours["toolUseResult"] == [{"type": "text", "text": "Lisbon"}]
    assert ours["sessionId"] == cli["sessionId"]
    # The original entries are untouched.
    assert [d.tool_use_id for d in deferred_calls(entries)] == [ASK, PICK]


def test_the_edit_marks_an_error_answer() -> None:
    edited = answer_deferred(_entries(), {ASK: TranscriptAnswer("no", is_error=True)})
    (block,) = _results(edited)[ASK]["message"]["content"]
    assert block["is_error"] is True


def test_the_edit_refuses_a_call_that_is_not_deferred() -> None:
    with pytest.raises(ValueError):
        answer_deferred(_entries(), {FETCH: TranscriptAnswer("x")})


# --- the recording, resumed through the adapter -------------------------------------------------


@pytest.fixture(autouse=True)
def anthropic_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-provider")
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()
    yield
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()


async def test_golden_resume_of_the_recording_loses_no_answer(tmp_path: Path) -> None:
    async def tools(_ri: RunInput) -> Toolset:
        return Toolset(tools={t.name: t for t in (build_ask_user_tool(), build_render_ui_tool())})

    cli = FakeCli(Script([Turn(text="Lisbon, blue, Example Domain.")]))
    harness = ClaudeSdkHarness(
        session_factory=cli,
        pool_provider=lambda: None,
        suggestions=False,
        temp_root=tmp_path,
        build_tools=tools,
    )
    events: list[TaskEvent] = []

    async def sink(e: TaskEvent) -> None:
        events.append(e)

    picker = {"name": "pickColor", "description": "d", "parameters": {"type": "object"}}
    result = await harness.run(
        RunInput(
            run_id="run-2",
            thread_id="t",
            mode="interactive",
            user_id=None,
            messages=({"id": "u1", "role": "user", "content": "three calls please"},),
            options={"model": "anthropic/claude-haiku-4.5"},
            tools=(picker,),
            resume=(
                ResumeAnswer(ASK, "resolved", {"value": "Lisbon"}),
                ResumeAnswer(PICK, "resolved", {"value": "blue"}),
            ),
            previous_run_id="run-1",
            previous_checkpoint=_checkpoint(),
        ),
        RunEmitter(run_id="run-2", sink=sink),
        asyncio.Event(),
    )
    (session,) = cli.sessions
    # The exact path: the stored session resumed with no prompt, every
    # pending call but the last answered in its transcript, the last re-run
    # by the CLI and given its answer — nothing lost.
    assert session.spec.resume == _checkpoint()["sessionId"]
    assert session.prompt is None
    assert session.lost == []
    assert session.rerun == PICK
    assert session.tool_results[PICK]["content"] == [{"type": "text", "text": "blue"}]
    resumed = session.resumed_entries or []
    assert _results(resumed)[ASK]["message"]["content"][0]["content"] == [
        {"type": "text", "text": "Lisbon"}
    ]
    assert isinstance(result.outcome, Succeeded)
