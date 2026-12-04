"""The evaluation script end to end against a real agent-py on the stub
harness (harness trials wave 7): `uvicorn agent_py.main:app` on a free
loopback port with `RUNS_STUB_HARNESS=true`, `RUNS_AGENTS=standard,deep,
stub-alt`, no env file and a dummy key on a closed port — so nothing is
spent and no developer key loads. `deep` runs its real LangGraph graph
over an in-process fake model; `standard` / `stub-alt` are steered with
`forwardedProps.conformance` to pause, fail or answer.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from harness_eval.cli import main
from harness_eval.server import STUB_ENV, local_agent_py

TASKS = """
[[task]]
id = "plain"
title = "Plain"
kind = "chat"
prompt = "Say hello."
good_answer = "Hello."

[[task]]
id = "approve"
title = "Paused for approval"
kind = "approval"
prompt = "Do the stub action."
good_answer = "It resumes."
forwarded_props = { conformance = { outcome = "interrupt" } }

[[task]]
id = "ui"
title = "A renderUI part"
kind = "ask user"
prompt = "Confirm something."
good_answer = "Declined."
forwarded_props = { conformance = { outcome = "interrupt", interrupt = "ui-part" } }

[[task]]
id = "fails"
title = "A failed run"
kind = "chat"
prompt = "Fail."
good_answer = "n/a"
forwarded_props = { conformance = { outcome = "fail" } }

[[task]]
id = "two-turns"
title = "Two turns"
kind = "multi-turn"
turns = ["First question.", "Second question."]
good_answer = "Both answered."

[[task]]
id = "searchy"
title = "Needs webSearch"
kind = "web search"
prompt = "Search."
good_answer = "n/a"
needs = ["webSearch"]
"""


@pytest.fixture(scope="module")
def agent_py(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    log = tmp_path_factory.mktemp("agent-py") / "agent-py.log"
    with local_agent_py(STUB_ENV, log_path=log) as url:
        yield url


def _run(tmp_path: Path, url: str, *extra: str) -> dict[str, Any]:
    tasks = tmp_path / "tasks.toml"
    tasks.write_text(TASKS, encoding="utf-8")
    out = tmp_path / "out"
    code = main(["--url", url, "--tasks", str(tasks), "--out", str(out), "--tools", "", *extra])
    assert code == 0
    results: dict[str, Any] = json.loads((out / "results.json").read_text(encoding="utf-8"))
    return results


def test_every_agent_every_task(agent_py: str, tmp_path: Path) -> None:
    results = _run(tmp_path, agent_py, "--yes")
    out = tmp_path / "out"
    assert results["selection"]["agents"] == ["standard", "deep", "stub-alt"]
    assert results["selection"]["models"] == ["anthropic/claude-haiku-4.5"]
    assert {(s["task"], s["reason"]) for s in results["skipped"]} == {
        ("searchy", "needs webSearch")
    }
    cases = {(c["task"], c["agent"]): c for c in results["cases"]}
    assert len(cases) == 5 * 3

    def m(task: str, agent: str) -> dict[str, Any]:
        measures: dict[str, Any] = cases[(task, agent)]["measures"]
        return measures

    # Plain: the agent's own text; deep's stub reports output tokens only.
    for agent, prefix in [
        ("standard", "Stub reply to"),
        ("deep", "Deep stub reply to"),
        ("stub-alt", "Stub-alt reply to"),
    ]:
        assert cases[("plain", agent)]["turns"][0]["answer"].startswith(prefix)
        assert m("plain", agent)["outcome"] == "succeeded"
    assert m("plain", "deep")["tokens"]["input_unreported"] is True
    assert m("plain", "deep")["tokens"]["input_tokens"] is None
    assert m("plain", "standard")["tokens"]["no_usage"] is True

    # A pause is answered by a resume run on the same thread, which succeeds.
    for agent in ("standard", "stub-alt"):
        approve = cases[("approve", agent)]
        assert (m("approve", agent)["outcome"], m("approve", agent)["resumes"]) == ("succeeded", 1)
        resume = approve["turns"][0]["segments"][1]
        assert resume["answers"][0]["payload"] == {"approved": True}
        assert approve["turns"][0]["answer"].endswith("=resolved")
        ui = cases[("ui", agent)]["turns"][0]
        assert ui["segments"][1]["answers"][0]["status"] == "cancelled"
        assert ui["answer"].endswith("=cancelled")
    # deep ignores the stub's steering: no pause.
    assert m("approve", "deep")["resumes"] == 0

    assert m("fails", "standard")["outcome"] == "failed: provider"
    assert m("two-turns", "deep")["runs"] == 2
    assert cases[("two-turns", "deep")]["turns"][1]["answer"].endswith("Second question.")

    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "| `fails` |" in summary and "failed: provider" in summary
    for case in results["cases"]:
        assert (out / case["transcript"]).is_file()
        events = (out / case["events"]).read_text(encoding="utf-8").splitlines()
        assert json.loads(events[0])["event"]["type"] == "RUN_STARTED"
    assert (out / "by-task" / "approve.md").is_file()


def test_agent_and_model_selection_and_rerender(agent_py: str, tmp_path: Path) -> None:
    results = _run(
        tmp_path,
        agent_py,
        "--yes",
        "--only",
        "plain",
        "--agents",
        "deep",
        "--models",
        "anthropic/claude-sonnet-4.6",
    )
    assert [(c["agent"], c["model"]) for c in results["cases"]] == [
        ("deep", "anthropic/claude-sonnet-4.6")
    ]
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"anthropic/claude-sonnet-4.6": {"input": 3, "output": 15}}))
    out = tmp_path / "out"
    assert main(["--report", str(out), "--prices", str(prices)]) == 0
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "## Cost" in summary
    assert "n/a" in summary  # deep's input tokens unreported → no cost


def test_real_models_need_confirmation(
    agent_py: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    tasks = tmp_path / "tasks.toml"
    tasks.write_text(TASKS, encoding="utf-8")
    # Not a terminal and no --yes: refuses before running anything.
    assert main(["--url", agent_py, "--tasks", str(tasks), "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o" / "results.json").exists()


def test_stub_mode_starts_its_own_server(tmp_path: Path) -> None:
    tasks = tmp_path / "tasks.toml"
    tasks.write_text(TASKS, encoding="utf-8")
    out = tmp_path / "out"
    assert main(["--stub", "--tasks", str(tasks), "--only", "plain", "--out", str(out)]) == 0
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert results["target"]["mode"] == "stub"
    assert len(results["cases"]) == 3
    assert (out / "agent-py.log").is_file()
