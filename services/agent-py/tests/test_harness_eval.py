"""The harness evaluation script (`harness_eval/`, harness trials wave 7):
SSE parsing, the stream fold and measurements, the task file and the
answers to a pause, the HTTP driver over a fake transport, the reports.
No server, no model. The end-to-end run against agent-py's stub harness is
`test_harness_eval_stub.py`.

Recorded streams come from the web app's fixtures
(`apps/web/lib/client/runs/fixtures/agent-py/*.sse`, recorded from agent-py
by `bun run fixtures:runs`).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from harness_eval.cli import catalog_served, choose_agents, choose_models, main, plan_cases
from harness_eval.cli import select_tasks as pick
from harness_eval.client import RunsClient, Served
from harness_eval.measure import (
    SegmentFold,
    SegmentRecord,
    TurnRecord,
    fold_events,
    measure_case,
    sum_usage,
)
from harness_eval.report import (
    case_cost,
    load_prices,
    render_summary,
    render_transcript,
    token_cells,
)
from harness_eval.sse import SseParser, parse_sse_text
from harness_eval.tasks import (
    DEFAULT_TASKS,
    Answers,
    Task,
    TaskFileError,
    answer_interrupts,
    load_tasks,
)

FIXTURES = Path(__file__).resolve().parents[3] / "apps/web/lib/client/runs/fixtures/agent-py"


def recorded(name: str) -> list[tuple[float, str | None, dict[str, Any]]]:
    """A fixture's events, 0.1 s apart."""
    messages = parse_sse_text((FIXTURES / f"{name}.sse").read_text(encoding="utf-8"))
    return [(0.1 * i, m.id, m.event) for i, m in enumerate(messages)]


def sse(*events: dict[str, Any], ids: bool = True) -> bytes:
    out = []
    for i, e in enumerate(events):
        head = f"id: {i + 1}\n" if ids and e["type"] not in ("RUN_STARTED", "RUN_FINISHED") else ""
        out.append(f"{head}data: {json.dumps(e)}\n\n")
    return "".join(out).encode()


# --- SSE ------------------------------------------------------------------------------


def test_sse_parser_follows_the_framing() -> None:
    p = SseParser()
    lines = [
        ": keep-alive",
        "id: 3.1",
        'data: {"type":"A",',
        'data: "x":1}',
        "",
        "data:{not json}",
        "",
        "data: [1]",
        "",
        "id: 4",
        "",
        'data: {"type":"B"}',
    ]
    got = [m for m in (p.feed(line) for line in lines) if m is not None]
    last = p.close()
    assert [(m.id, m.event) for m in got] == [("3.1", {"type": "A", "x": 1})]
    assert last is not None and last.id is None and last.event == {"type": "B"}


def test_parse_sse_text_reads_a_recorded_stream_with_crlf() -> None:
    body = 'data: {"type":"RUN_STARTED"}\r\n\r\nid: 1\r\ndata: {"type":"STEP_STARTED"}\r\n\r\n'
    msgs = parse_sse_text(body)
    assert [(m.id, m.event["type"]) for m in msgs] == [(None, "RUN_STARTED"), ("1", "STEP_STARTED")]


# --- the fold, over recorded agent-py streams -----------------------------------------


def test_fold_interrupted_run() -> None:
    f = fold_events(recorded("memory-interrupt-choice"))
    assert f.outcome == "interrupted"
    assert f.text == "Let me ask."
    assert f.model_steps == 1 and f.answer_steps == 0
    assert [(c.name, json.loads(c.args)["prompt"]) for c in f.tool_calls] == [
        ("askUser", "Which one?")
    ]
    assert [i["id"] for i in f.interrupts] == ["c-ask"]
    assert f.usage == []  # a pause reports none
    assert f.ttft_s is not None


def test_fold_resume_run_counts_the_answer_step_apart() -> None:
    f = fold_events(recorded("memory-resume-choice"))
    assert f.outcome == "succeeded"
    assert f.answer_steps == 1 and f.model_steps == 1
    assert f.tool_calls == []
    assert [(r.tool_call_id, r.name) for r in f.foreign_results] == [("c-ask", "askUser")]
    assert f.text == "You picked A." == f.result_text
    assert f.usage[0]["inputTokens"] == 11


def test_fold_reasoning_tool_call_and_result() -> None:
    f = fold_events(recorded("stream-reasoning"))
    assert f.reasoning == "Look it up."
    assert f.routed_model == "anthropic/claude-sonnet-4.6"
    (call,) = f.tool_calls
    assert call.name == "webSearch" and json.loads(call.args) == {"query": "sky colour"}
    assert call.result is not None and json.loads(call.result)["summary"] == "1 result"
    assert f.model_steps == 2
    assert [i["kind"] for i in f.trace] == ["reasoning", "tool_call", "tool_result", "text"]


def test_fold_plan_and_activities() -> None:
    f = fold_events(recorded("stream-parts"))
    assert f.plan_updates == 2
    assert f.plan is not None and [i["status"] for i in f.plan] == ["completed", "completed"]
    assert {c.name for c in f.tool_calls} >= {"generateImage", "runCode", "renderUI"}
    assert not f.unknown_events


@pytest.mark.parametrize(
    ("name", "outcome", "code"),
    [("memory-error", "failed", "upstream"), ("memory-cancel", "cancelled", None)],
)
def test_fold_failed_and_cancelled(name: str, outcome: str, code: str | None) -> None:
    f = fold_events(recorded(name))
    assert f.outcome == outcome and f.error_code == code


def test_fold_subagents_and_unknown_events() -> None:
    f = fold_events(
        [
            (0.0, None, {"type": "RUN_STARTED", "runId": "r"}),
            (0.1, "1", {"type": "STEP_STARTED", "stepName": "step-1"}),
            (
                0.2,
                "2",
                {
                    "type": "SUBAGENT_STARTED",
                    "subagentRunId": "s1",
                    "name": "researcher",
                    "metadata": {"hummingbird": {"subgoal": "find (a)"}},
                },
            ),
            (0.3, "3", {"type": "SUBAGENT_FINISHED", "subagentRunId": "s1"}),
            (0.4, "4", {"type": "SOMETHING_NEW"}),
            (0.5, "5", {"type": "STEP_FINISHED", "stepName": "step-1"}),
        ]
    )
    assert f.outcome == "incomplete"
    assert f.subagents == 1
    assert f.trace[0] == {
        "kind": "subagent_start",
        "id": "s1",
        "name": "researcher",
        "subgoal": "find (a)",
    }
    assert f.unknown_events == {"SOMETHING_NEW": 1}
    assert f.last_cursor == "5"


# --- usage and a case's measurements --------------------------------------------------


def test_usage_lower_bound_when_a_run_paused() -> None:
    t = sum_usage(
        [
            ("interrupted", []),
            ("succeeded", [{"model": "m", "inputTokens": 100, "outputTokens": 20}]),
        ]
    )
    assert (t.input_tokens, t.output_tokens) == (100, 20)
    assert t.partial_runs == 1 and t.paused_runs == 1
    assert token_cells(_plain(t)) == ("≥100", "≥20")


def test_usage_input_unreported_is_na_not_zero() -> None:
    t = sum_usage([("succeeded", [{"model": "m", "inputTokens": 0, "outputTokens": 9}])])
    assert t.input_unreported and t.input_tokens is None and t.output_tokens == 9
    assert token_cells(_plain(t)) == ("n/a", "9")


def test_usage_none_at_all() -> None:
    t = sum_usage([("succeeded", [])])
    assert t.no_usage and token_cells(_plain(t)) == ("n/a", "n/a")


def test_usage_sums_models_and_cache_parts() -> None:
    t = sum_usage(
        [
            (
                "succeeded",
                [
                    {
                        "model": "a",
                        "inputTokens": 1000,
                        "outputTokens": 10,
                        "cachedInputTokens": 600,
                        "cacheWriteInputTokens": 100,
                    },
                    {"model": "b", "inputTokens": 50, "outputTokens": 5},
                ],
            ),
            ("succeeded", [{"model": "a", "inputTokens": 10, "outputTokens": 1}]),
        ]
    )
    assert (t.input_tokens, t.output_tokens, t.cached_input_tokens) == (1060, 16, 600)
    assert t.by_model["a"]["inputTokens"] == 1010 and t.by_model["b"]["outputTokens"] == 5


def _plain(t: Any) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(t)


def _seg(fold: SegmentFold, wall: float, previous: str | None = None) -> SegmentRecord:
    return SegmentRecord(fold=fold, wall_s=wall, previous_run_id=previous)


def test_measure_case_sums_runs_and_times_first_token_across_a_pause() -> None:
    paused = fold_events(recorded("memory-interrupt-choice"))
    paused.ttft_s = None  # pretend the paused run streamed no text
    resumed = fold_events(recorded("memory-resume-choice"))
    turn = TurnRecord(0, "q", [_seg(paused, 2.0), _seg(resumed, 1.5, previous="p")])
    m = measure_case([turn])
    assert m.outcome == "succeeded"
    assert (m.runs, m.resumes, m.wall_s) == (2, 1, 3.5)
    assert m.ttft_s is not None and 2.0 < m.ttft_s < 3.5
    assert (m.model_steps, m.answer_steps, m.tool_calls, m.tools) == (2, 1, 1, {"askUser": 1})
    assert m.tokens.paused_runs == 1 and m.tokens.output_tokens == 7


def test_measure_case_names_the_first_turn_that_did_not_succeed() -> None:
    ok = fold_events(recorded("memory-interactive"))
    bad = fold_events(recorded("memory-error"))
    m = measure_case([TurnRecord(0, "a", [_seg(ok, 1.0)]), TurnRecord(1, "b", [_seg(bad, 1.0)])])
    assert m.outcome == "turn 2: failed: upstream"
    refused = SegmentRecord(fold=SegmentFold(), wall_s=0.0, refused_code="agent_unavailable")
    assert measure_case([TurnRecord(0, "a", [refused])]).outcome == "refused: agent_unavailable"


# --- the task file --------------------------------------------------------------------


def test_the_fixed_task_set_loads() -> None:
    tasks = load_tasks(DEFAULT_TASKS)
    required = [t for t in tasks if not t.optional]
    assert 10 <= len(required) <= 15
    kinds = {t.kind for t in tasks}
    assert {"chat", "reasoning", "web search", "research", "delegation", "approval"} <= kinds
    assert {"ask user", "multi-turn", "summarize"} <= kinds
    assert any(len(t.turns) > 1 for t in tasks)
    assert any(t.require_approval_for and not t.answers.approval for t in tasks)
    assert all(t.good_answer for t in tasks)
    # Only tools an anonymous run gets without extra infrastructure, unless declared.
    for t in tasks:
        if "webSearch" in t.skills and "webFetch" not in t.skills:
            assert "webSearch" in t.needs
        if "codeInterpreter" in t.skills:
            assert t.optional and "runCode" in t.needs


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "t.toml"
    p.write_text(body, encoding="utf-8")
    return p


@pytest.mark.parametrize(
    "body",
    [
        '[[task]]\nid = "a"\ntitle = "t"\nkind = "k"\nprompt = "p"\ngood_answer = "g"\ntypo = 1\n',
        '[[task]]\nid = "a"\ntitle = "t"\nkind = "k"\nprompt = "p"\nturns = ["p"]\ngood_answer = "g"\n',
        '[[task]]\nid = "a"\ntitle = "t"\nkind = "k"\nprompt = "p"\ngood_answer = "g"\n[task.answers]\napproval = "maybe"\n',
        '[[task]]\nid = "A!"\ntitle = "t"\nkind = "k"\nprompt = "p"\ngood_answer = "g"\n',
        '[[task]]\nid = "a"\ntitle = "t"\nkind = "k"\nprompt = "p"\n',
    ],
)
def test_task_file_errors(tmp_path: Path, body: str) -> None:
    with pytest.raises(TaskFileError):
        load_tasks(_write(tmp_path, body))


def test_forwarded_props_like_the_browser() -> None:
    t = Task(
        id="x",
        title="t",
        kind="k",
        turns=("hi",),
        good_answer="g",
        skills=("webFetch",),
        require_approval_for=("webFetch",),
        max_steps=8,
        forwarded_props={"conformance": {"outcome": "interrupt"}},
    )
    assert t.forwarded(model="m", agent="native") == {
        "model": "m",
        "skills": [{"id": "webFetch"}],
        "requireApprovalFor": ["webFetch"],
        "maxSteps": 8,
        "conformance": {"outcome": "interrupt"},
    }
    assert t.forwarded(model="m", agent="deep")["agent"] == "deep"
    assert "agent" not in t.forwarded(model="m", agent="standard")  # the former id (H38)


# --- answering a pause ----------------------------------------------------------------


def _interrupt(reason: str, **hb: Any) -> dict[str, Any]:
    return {"id": f"i-{reason}", "reason": reason, "metadata": {"hummingbird": hb}}


def test_answers_approval_input_choice_and_ui() -> None:
    options = [{"id": "js", "label": "JavaScript"}, {"id": "py", "label": "Python"}]
    got = answer_interrupts(
        [
            _interrupt("approval", tool="webFetch"),
            _interrupt("input", tool="askUser"),
            _interrupt("choice", tool="askUser", options=options),
            _interrupt("ui-part", tool="renderUI"),
        ],
        Answers(approval=False, input="a CLI tool", choice=("python",)),
    )
    assert got == [
        {"interruptId": "i-approval", "status": "resolved", "payload": {"approved": False}},
        {"interruptId": "i-input", "status": "resolved", "payload": {"value": "a CLI tool"}},
        {"interruptId": "i-choice", "status": "resolved", "payload": {"selection": ["py"]}},
        {"interruptId": "i-ui-part", "status": "cancelled"},
    ]


def test_answers_without_a_canned_answer_decline_or_pick_the_first() -> None:
    options = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    got = answer_interrupts(
        [_interrupt("input"), _interrupt("choice", options=options, multi=True)],
        Answers(choice=("zzz",)),
    )
    assert got[0] == {"interruptId": "i-input", "status": "cancelled"}
    assert got[1]["payload"] == {"selection": ["a"]}
    multi = answer_interrupts(
        [_interrupt("choice", options=options, multi=True)], Answers(choice=("a", "b"))
    )
    assert multi[0]["payload"] == {"selection": ["a", "b"]}


# --- the HTTP driver, over a fake agent-py --------------------------------------------


class FakeAgentPy:
    """Answers `POST /v1/runs` with scripted streams, recording requests."""

    def __init__(self, script: list[Callable[[httpx.Request], httpx.Response]]) -> None:
        self.script = script
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.script.pop(0)(request)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST" and r.content]


def stream(
    *events: dict[str, Any], token: str = "tok"
) -> Callable[[httpx.Request], httpx.Response]:
    def answer(request: httpx.Request) -> httpx.Response:
        run_id = json.loads(request.content)["runId"] if request.content else "r"
        evs = [{**e, "runId": run_id} if e["type"] == "RUN_STARTED" else e for e in events]
        return httpx.Response(
            200,
            content=sse(*evs),
            headers={"content-type": "text/event-stream", "X-Run-Token": token},
        )

    return answer


def text_run(text: str, usage: int = 5) -> Callable[[httpx.Request], httpx.Response]:
    return stream(
        {"type": "RUN_STARTED", "threadId": "t"},
        {"type": "STEP_STARTED", "stepName": "step-1"},
        {"type": "TEXT_MESSAGE_START", "messageId": "m", "role": "assistant"},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m", "delta": text},
        {"type": "TEXT_MESSAGE_END", "messageId": "m"},
        {"type": "STEP_FINISHED", "stepName": "step-1"},
        {
            "type": "RUN_FINISHED",
            "outcome": {"type": "success"},
            "usage": [{"model": "m", "inputTokens": usage, "outputTokens": 1}],
        },
    )


def paused_run() -> Callable[[httpx.Request], httpx.Response]:
    return stream(
        {"type": "RUN_STARTED", "threadId": "t"},
        {"type": "STEP_STARTED", "stepName": "step-1"},
        {"type": "TOOL_CALL_START", "toolCallId": "c1", "toolCallName": "webFetch"},
        {"type": "TOOL_CALL_ARGS", "toolCallId": "c1", "delta": '{"url":"https://x"}'},
        {"type": "TOOL_CALL_END", "toolCallId": "c1"},
        {"type": "STEP_FINISHED", "stepName": "step-1"},
        {
            "type": "RUN_FINISHED",
            "outcome": {
                "type": "interrupt",
                "interrupts": [{"id": "c1", "reason": "approval", "toolCallId": "c1"}],
            },
        },
    )


def _client(fake: FakeAgentPy, **kw: Any) -> RunsClient:
    return RunsClient(
        "http://agent.test", http=httpx.Client(transport=httpx.MockTransport(fake)), **kw
    )


TASK = Task(
    id="x",
    title="t",
    kind="k",
    turns=("first?", "second?"),
    good_answer="g",
    require_approval_for=("webFetch",),
)


def test_run_case_resumes_and_carries_history_like_the_browser() -> None:
    fake = FakeAgentPy([paused_run(), text_run("one"), text_run("two")])
    case = _client(fake).run_case(TASK, agent="deep", model="m")
    first, resume, second = fake.bodies()
    # The resume: same thread and history, previousRunId + resume[], the run's token.
    assert resume["threadId"] == first["threadId"] == second["threadId"]
    assert resume["messages"] == first["messages"]
    assert resume["forwardedProps"]["previousRunId"] == first["runId"]
    assert resume["forwardedProps"]["agent"] == "deep"
    assert resume["resume"] == [
        {"interruptId": "c1", "status": "resolved", "payload": {"approved": True}}
    ]
    assert "X-Run-Token" not in fake.requests[0].headers
    assert fake.requests[1].headers["X-Run-Token"] == "tok"
    # Turn 2 sends turn 1's user message and the assistant's text for it.
    assert [(m["role"], m["content"]) for m in second["messages"]] == [
        ("user", "first?"),
        ("assistant", "one"),
        ("user", "second?"),
    ]
    for body in (first, resume, second):
        assert {"tools", "context", "state"} <= set(body)
    m = measure_case(case.turns)
    assert (m.outcome, m.runs, m.resumes, m.tool_calls) == ("succeeded", 3, 1, 1)
    assert m.tokens.paused_runs == 1 and m.tokens.input_tokens == 10
    assert {e["run"] for e in case.events} == {b["runId"] for b in fake.bodies()}


def test_run_case_stops_at_the_resume_cap() -> None:
    task = Task(id="x", title="t", kind="k", turns=("q",), good_answer="g", max_resumes=1)
    fake = FakeAgentPy([paused_run(), paused_run()])
    case = _client(fake).run_case(task, agent="native", model="m")
    assert len(fake.requests) == 2
    assert case.turns[0].unanswered
    assert measure_case(case.turns).outcome == "interrupted (unanswered)"


def test_run_case_retries_429_and_records_a_refusal() -> None:
    slept: list[float] = []

    def limited(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"code": "rate_limit"}, headers={"Retry-After": "3"})

    def refused(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": "agent_unavailable", "message": "no"})

    fake = FakeAgentPy([limited, refused])
    case = _client(fake, sleep=slept.append).run_case(TASK, agent="deep", model="m")
    assert slept == [3.0]
    assert len(case.turns) == 1  # a refusal ends the case
    seg = case.turns[0].segments[0]
    assert (seg.http_status, seg.refused_code, seg.refused_message) == (
        400,
        "agent_unavailable",
        "no",
    )
    # The retry reused the run id: a refused start created nothing.
    first, second = fake.bodies()
    assert first["runId"] == second["runId"]


def test_run_case_rejoins_a_broken_stream_from_its_cursor() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        body = sse(
            {"type": "RUN_STARTED", "threadId": "t", "runId": "r"},
            {"type": "STEP_STARTED", "stepName": "step-1"},
        )

        class Cut(httpx.SyncByteStream):
            def __iter__(self) -> Any:
                yield body
                raise httpx.ReadError("cut")

        return httpx.Response(
            200, stream=Cut(), headers={"content-type": "text/event-stream", "X-Run-Token": "tok"}
        )

    def rejoin(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.params["after"] == "2"
        assert request.headers["X-Run-Token"] == "tok"
        return httpx.Response(
            200,
            content="id: 3\ndata: "
            + json.dumps({"type": "STEP_FINISHED", "stepName": "step-1"})
            + "\n\ndata: "
            + json.dumps({"type": "RUN_FINISHED", "outcome": {"type": "success"}})
            + "\n\n",
            headers={"content-type": "text/event-stream"},
        )

    task = Task(id="x", title="t", kind="k", turns=("q",), good_answer="g")
    fake = FakeAgentPy([broken, rejoin])
    case = _client(fake).run_case(task, agent="native", model="m")
    seg = case.turns[0].segments[0]
    assert seg.rejoins == 1 and seg.client_error is None
    assert seg.fold.outcome == "succeeded" and seg.fold.model_steps == 1


def test_served_reads_the_models_listing() -> None:
    def models(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [{"id": "a", "agents": ["native", "deep"]}, {"id": "b"}],
                "defaultModel": "a",
            },
        )

    served = _client(FakeAgentPy([models])).served()
    assert served == Served({"a": ["native", "deep"], "b": ["native"]}, "a")


def test_served_reads_an_older_targets_former_native_id() -> None:
    """A target from before H38 lists `standard`: read as `native`."""

    def models(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"models": [{"id": "a", "agents": ["standard", "deep"]}], "defaultModel": "a"}
        )

    served = _client(FakeAgentPy([models])).served()
    assert served == Served({"a": ["native", "deep"]}, "a")


# --- choosing the cases ---------------------------------------------------------------


def test_case_selection() -> None:
    tasks = load_tasks(DEFAULT_TASKS)
    chosen, skipped = pick(tasks, only=None, skip=None, include_optional=False, tools=set())
    assert "web-search-fact" not in {t.id for t in chosen}
    assert {s["task"] for s in skipped} == {"web-search-fact"}
    assert "run-code" not in {t.id for t in chosen} | {s["task"] for s in skipped}
    with pytest.raises(TaskFileError):
        pick(tasks, only=["nope"], skip=None, include_optional=False, tools=set())

    served = Served({"m1": ["native", "deep"], "m2": ["native"]}, "m1")
    assert choose_models(served, None) == ["m1"]  # no default model served → the default
    assert choose_agents(served, ["m1", "m2"], None) == ["native", "deep"]
    cases, combo_skips = plan_cases(chosen[:1], ["native", "deep"], ["m1", "m2"], served)
    assert [(a, m) for _, a, m in cases] == [("native", "m1"), ("deep", "m1"), ("native", "m2")]
    assert combo_skips == [
        {"task": chosen[0].id, "agent": "deep", "model": "m2", "reason": "not offered"}
    ]


def test_dry_run_calls_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    # `standard` is the native agent's former id (H38): read as `native`.
    assert main(["--dry-run", "--agents", "standard,deep"]) == 0
    out = capsys.readouterr().out
    assert "Agents: native, deep" in out
    assert "config/models.json" in out
    assert "web-search-fact · deep · anthropic/claude-haiku-4.5" in out
    assert "Rough token guess" in out
    assert catalog_served(None).models["anthropic/claude-haiku-4.5"] == [
        "native",
        "deep",
        "claude-sdk",
    ]


# --- reports --------------------------------------------------------------------------


def test_prices_are_only_what_the_user_supplies(tmp_path: Path) -> None:
    good = tmp_path / "p.json"
    good.write_text(json.dumps({"m": {"input": 1, "output": 5, "cachedInput": 0.1}}))
    prices = load_prices(good)
    case = {
        "model": "m",
        "measures": {
            "tokens": {
                "by_model": {
                    "m": {
                        "inputTokens": 1_000_000,
                        "outputTokens": 100_000,
                        "cachedInputTokens": 500_000,
                        "cacheWriteInputTokens": 0,
                    }
                },
                "partial_runs": 1,
            }
        },
    }
    cost, lower = case_cost(case, prices)
    assert cost == pytest.approx(0.5 * 1 + 0.5 * 0.1 + 0.1 * 5) and lower
    assert case_cost(case, None) == (None, False)
    assert case_cost({**case, "model": "other"}, {"x": {"input": 1, "output": 1}})[0] is None
    unreported = {"model": "m", "measures": {"tokens": {"input_unreported": True}}}
    assert case_cost(unreported, prices) == (None, False)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"m": {"input": 1}}))
    with pytest.raises(ValueError):
        load_prices(bad)


def _results(tmp_path: Path) -> dict[str, Any]:
    from harness_eval.cli import case_json, task_json
    from harness_eval.client import CaseRun

    task = Task(id="x", title="T", kind="k", turns=("q",), good_answer="good", needs=("webSearch",))
    turn = TurnRecord(
        0,
        "q",
        [
            _seg(fold_events(recorded("memory-interrupt-choice")), 1.0),
            _seg(fold_events(recorded("memory-resume-choice")), 1.0, previous="p"),
        ],
    )
    case = case_json(task, "deep", "m", CaseRun([turn]), "now")
    return {
        "started_at": "s",
        "finished_at": "f",
        "target": {"url": "u", "mode": "stub"},
        "selection": {"tasks": ["x"], "agents": ["native", "deep"], "models": ["m"]},
        "tasks": {"x": task_json(task)},
        "skipped": [{"task": "x", "agent": "native", "model": "m", "reason": "not offered"}],
        "cases": [json.loads(json.dumps(case))],
    }


def test_summary_and_transcript_render() -> None:
    results = _results(Path("."))
    summary = render_summary(results, prices={"m": {"input": 1.0, "output": 2.0}})
    assert "| `x` | *not offered* | [succeeded](transcripts/x__deep__m.md) |" in summary
    assert "≥" in summary  # the paused run reported no usage
    assert "## Cost" in summary
    assert "`x` needs `webSearch`, and no case called it" in summary
    case = results["cases"][0]
    md = render_transcript(case, results["tasks"]["x"], prices=None)
    assert "> good" in md
    assert "#### Run 2 (resume)" in md
    assert '"selection"' not in md  # no answers recorded on this synthetic resume
    assert "**Tool call** `askUser`" in md and "**Tool result** `askUser`" in md
    assert "**Paused on**" in md
