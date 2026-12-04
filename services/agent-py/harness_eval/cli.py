"""The command line: pick the cases, run them, write the reports.

    cd services/agent-py
    uv run python -m harness_eval --dry-run                 # the cases, runs, a token estimate
    uv run python -m harness_eval --stub --yes              # free: the stub harness, end to end
    uv run python -m harness_eval --serve --env-file ../../../services/agent-py/.env
    uv run python -m harness_eval --url http://127.0.0.1:8000 --models anthropic/claude-haiku-4.5
    uv run python -m harness_eval --report harness_eval/results/<dir> --prices prices.json

See `services/agent-py/README.md` § Harness evaluation.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .client import CaseRun, RunsClient, Served
from .measure import measure_case, segment_status
from .report import case_slug, load_prices, write_reports
from .server import AGENT_PY_DIR, STUB_ENV, env_file_keys, local_agent_py, real_env
from .tasks import (
    DEFAULT_TASKS,
    NATIVE_AGENT,
    Task,
    TaskFileError,
    canonical_agent,
    load_tasks,
)

__all__ = ["DEFAULT_MODELS", "main"]

DEFAULT_MODELS: tuple[str, ...] = ("anthropic/claude-haiku-4.5", "minimax/minimax-m3.1-flash")
"""H34: the two cheapest models offering every agent on the
owner's keys. `--models` overrides; models the target doesn't serve are
dropped (none left → the target's default model)."""

DEFAULT_SERVE_AGENTS = "native,deep,claude-sdk"
"""`RUNS_AGENTS` for `--serve`: every trial agent. The checkout's dev
environment (`uv sync`) installs both SDKs; without the `claude-sdk` one,
agent-py refuses to boot with it listed, so pass `--serve-agents`."""

DEFAULT_OUT = AGENT_PY_DIR / "harness_eval" / "results"

# Tool → the agent-py variable that makes a deploy offer it (`--serve`).
_TOOL_KEYS = {"webSearch": "TAVILY_API_KEY", "runCode": "CODE_SANDBOX_BASE_URL"}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m harness_eval",
        description="Run the harness-trials evaluation tasks against agent-py (H5).",
    )
    where = p.add_mutually_exclusive_group()
    where.add_argument("--url", help="a running agent-py (default http://127.0.0.1:8000)")
    where.add_argument(
        "--serve",
        action="store_true",
        help="start agent-py from this checkout on a free port, with its own .env (real models)",
    )
    where.add_argument(
        "--stub",
        action="store_true",
        help="start agent-py with the model-free stub harness (spends nothing)",
    )
    where.add_argument(
        "--report", type=Path, metavar="DIR", help="re-render the reports of a finished run"
    )
    p.add_argument("--env-file", type=Path, help="--serve: the .env agent-py reads")
    p.add_argument(
        "--serve-agents",
        default=DEFAULT_SERVE_AGENTS,
        help=f"--serve: RUNS_AGENTS (default {DEFAULT_SERVE_AGENTS})",
    )
    p.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="the task file (TOML)")
    p.add_argument("--only", help="comma-separated task ids")
    p.add_argument("--skip", help="comma-separated task ids to leave out")
    p.add_argument("--include-optional", action="store_true", help="also run optional tasks")
    p.add_argument("--agents", help="comma-separated agent ids (default: every served agent)")
    p.add_argument(
        "--models", help=f"comma-separated model ids (default: {','.join(DEFAULT_MODELS)})"
    )
    p.add_argument(
        "--tools",
        help="tools the target offers, for tasks' `needs` (default: webSearch with --url; "
        "read from the .env's key names with --serve; none with --stub)",
    )
    p.add_argument("--out", type=Path, help=f"output directory (default {DEFAULT_OUT}/<time>)")
    p.add_argument("--prices", type=Path, help="JSON price map, US$/MTok (see report.py)")
    p.add_argument("--timeout", type=float, default=900.0, help="seconds per run (default 900)")
    p.add_argument("--dry-run", action="store_true", help="list the cases; call nothing")
    p.add_argument("--yes", action="store_true", help="don't ask before spending")
    return p


def _csv(raw: str | None) -> list[str] | None:
    return None if raw is None else [x.strip() for x in raw.split(",") if x.strip()]


def _agents(raw: str | None) -> list[str] | None:
    """`--agents`, a former id (`standard`) read as its agent."""
    ids = _csv(raw)
    return None if ids is None else list(dict.fromkeys(canonical_agent(a) for a in ids))


def _say(message: str) -> None:
    print(message, flush=True)


# --- choosing the cases ---------------------------------------------------------------


def select_tasks(
    tasks: Sequence[Task],
    *,
    only: list[str] | None,
    skip: list[str] | None,
    include_optional: bool,
    tools: set[str],
) -> tuple[list[Task], list[dict[str, str]]]:
    """The tasks to run, and `{task, agent: "*", model: "*", reason}` for
    the ones left out by `needs` (a tool the target doesn't offer)."""
    known = {t.id for t in tasks}
    for tid in [*(only or []), *(skip or [])]:
        if tid not in known:
            raise TaskFileError(f"unknown task id {tid!r}")
    chosen, skipped = [], []
    for t in tasks:
        if only is not None and t.id not in only:
            continue
        if skip and t.id in skip:
            continue
        if t.optional and not include_optional and not (only and t.id in only):
            continue
        missing = [n for n in t.needs if n not in tools]
        if missing:
            skipped.append(
                {"task": t.id, "agent": "*", "model": "*", "reason": f"needs {', '.join(missing)}"}
            )
            continue
        chosen.append(t)
    return chosen, skipped


def choose_models(served: Served, wanted: list[str] | None) -> list[str]:
    if wanted is not None:
        unknown = [m for m in wanted if m not in served.models]
        if unknown:
            raise SystemExit(f"not served by the target: {', '.join(unknown)}")
        return wanted
    models = [m for m in DEFAULT_MODELS if m in served.models]
    if not models and served.default_model in served.models:
        models = [str(served.default_model)]
    if not models:
        raise SystemExit("the target serves no model (no provider configured?)")
    return models


def choose_agents(served: Served, models: list[str], wanted: list[str] | None) -> list[str]:
    offered: list[str] = []
    for m in models:
        for a in served.models.get(m, []):
            if a not in offered:
                offered.append(a)
    if wanted is None:
        return offered
    unknown = [a for a in wanted if a not in offered]
    if unknown:
        raise SystemExit(
            f"not offered for {', '.join(models)}: {', '.join(unknown)} "
            f"(offered: {', '.join(offered)})"
        )
    return wanted


def plan_cases(
    tasks: Sequence[Task], agents: list[str], models: list[str], served: Served
) -> tuple[list[tuple[Task, str, str]], list[dict[str, str]]]:
    """Every task x model x agent, the agents of a task side by side; a
    combination the target doesn't offer is skipped, not called."""
    cases, skipped = [], []
    for t in tasks:
        for m in models:
            for a in agents:
                if a in served.models.get(m, []):
                    cases.append((t, a, m))
                else:
                    skipped.append({"task": t.id, "agent": a, "model": m, "reason": "not offered"})
    return cases, skipped


def catalog_served(agents_filter: list[str] | None) -> Served:
    """`--dry-run` without a reachable target: what the catalog would
    offer if every provider and agent were on."""
    path = AGENT_PY_DIR.parents[1] / "config" / "models.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    models: dict[str, list[str]] = {}
    for m in catalog.get("models", []):
        listed = [canonical_agent(a) for a in m.get("agents") or []]
        agents = [NATIVE_AGENT, *[a for a in dict.fromkeys(listed) if a != NATIVE_AGENT]]
        models[m["id"]] = [a for a in agents if agents_filter is None or a in agents_filter]
    return Served(models, catalog.get("default"))


def _estimate(cases: Sequence[tuple[Task, str, str]], prices_path: Path | None) -> list[str]:
    runs = sum(len(t.turns) for t, _, _ in cases)
    pauses = sum(
        len(t.turns) if (t.require_approval_for or t.answers.input or t.answers.choice) else 0
        for t, _, _ in cases
    )
    tin = sum(t.est_input_tokens for t, _, _ in cases)
    tout = sum(t.est_output_tokens for t, _, _ in cases)
    lines = [
        f"{len(cases)} cases, {runs} turns → about {runs + pauses} runs "
        f"({pauses} expected resumes; more if a model pauses more than once).",
        f"Rough token guess (the task file's est_* — a guess, not a measurement): "
        f"~{tin:,} input / ~{tout:,} output.",
    ]
    if prices_path is not None:
        prices = load_prices(prices_path)
        total, missing = 0.0, set()
        for t, _, m in cases:
            price = prices.get(m)
            if price is None:
                missing.add(m)
                continue
            total += (
                t.est_input_tokens * price["input"] + t.est_output_tokens * price["output"]
            ) / 1e6
        lines.append(
            f"Estimated cost from the price map: ~${total:.2f}"
            + (f" (no price for {', '.join(sorted(missing))})" if missing else "")
        )
    return lines


# --- running --------------------------------------------------------------------------


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=AGENT_PY_DIR,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def case_json(task: Task, agent: str, model: str, run: CaseRun, started_at: str) -> dict[str, Any]:
    slug = case_slug(task.id, agent, model)
    turns = []
    for t in run.turns:
        turns.append(
            {
                "index": t.index,
                "user": t.user,
                "answer": t.answer,
                "unanswered": t.unanswered,
                "segments": [{**asdict(s), "status": segment_status(s)} for s in t.segments],
            }
        )
    return {
        "task": task.id,
        "agent": agent,
        "model": model,
        "started_at": started_at,
        "transcript": f"transcripts/{slug}.md",
        "events": f"events/{slug}.jsonl",
        "measures": asdict(measure_case(run.turns)),
        "turns": turns,
    }


def task_json(t: Task) -> dict[str, Any]:
    return {
        "id": t.id,
        "title": t.title,
        "kind": t.kind,
        "turns": list(t.turns),
        "good_answer": t.good_answer,
        "skills": list(t.skills),
        "require_approval_for": list(t.require_approval_for),
        "max_steps": t.max_steps,
        "needs": list(t.needs),
    }


def _write_json(path: Path, data: object) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def run_cases(
    client: RunsClient,
    cases: Sequence[tuple[Task, str, str]],
    results: dict[str, Any],
    out_dir: Path,
    prices: dict[str, dict[str, float]] | None,
) -> None:
    (out_dir / "events").mkdir(parents=True, exist_ok=True)
    try:
        for n, (task, agent, model) in enumerate(cases, 1):
            _say(f"[{n}/{len(cases)}] {task.id} · {agent} · {model}")
            started = datetime.now(UTC).isoformat(timespec="seconds")
            run = client.run_case(task, agent=agent, model=model, progress=_say)
            case = case_json(task, agent, model, run, started)
            with (out_dir / case["events"]).open("w", encoding="utf-8") as f:
                for e in run.events:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            results["cases"].append(case)
            _write_json(out_dir / "results.json", results)
            m = case["measures"]
            _say(f"  → {m['outcome']} · {m['wall_s']:.1f}s · {m['model_steps']} steps")
    finally:
        results["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        _write_json(out_dir / "results.json", results)
        write_reports(out_dir, results, prices=prices)
        _say(f"Reports: {out_dir / 'summary.md'}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    prices = load_prices(args.prices) if args.prices else None

    if args.report is not None:
        results = json.loads((args.report / "results.json").read_text(encoding="utf-8"))
        write_reports(args.report, results, prices=prices)
        _say(f"Reports: {args.report / 'summary.md'}")
        return 0

    try:
        all_tasks = load_tasks(args.tasks)
    except TaskFileError as exc:
        _say(f"error: {exc}")
        return 2

    mode = "stub" if args.stub else "serve" if args.serve else "url"
    env_file = args.env_file.resolve() if args.env_file else None
    if args.tools is not None:
        tools = set(_csv(args.tools) or [])
    elif mode == "stub":
        tools = set()
    elif mode == "serve":
        keys = env_file_keys(env_file or AGENT_PY_DIR / ".env")
        tools = {tool for tool, key in _TOOL_KEYS.items() if key in keys}
    else:
        tools = {"webSearch"}

    try:
        tasks, task_skips = select_tasks(
            all_tasks,
            only=_csv(args.only),
            skip=_csv(args.skip),
            include_optional=args.include_optional,
            tools=tools,
        )
    except TaskFileError as exc:
        _say(f"error: {exc}")
        return 2
    for s in task_skips:
        _say(f"skip {s['task']}: {s['reason']}")

    if args.dry_run:
        served = None
        if args.url:
            try:
                served = RunsClient(args.url).served()
            except httpx.HTTPError:
                _say(f"({args.url} not reachable — using the catalog)")
        if served is None:
            served = catalog_served(_agents(args.agents))
            _say("Agents and models from config/models.json (as if every provider were on).")
        models = choose_models(served, _csv(args.models))
        agents = choose_agents(served, models, _agents(args.agents))
        cases, combo_skips = plan_cases(tasks, agents, models, served)
        _say(f"Tasks:  {', '.join(t.id for t in tasks)}")
        _say(f"Agents: {', '.join(agents)}")
        _say(f"Models: {', '.join(models)}")
        for t, a, m in cases:
            _say(f"  {t.id} · {a} · {m} ({len(t.turns)} turn(s))")
        for s in combo_skips:
            _say(f"  skip {s['task']} · {s['agent']} · {s['model']}: {s['reason']}")
        for line in _estimate(cases, args.prices):
            _say(line)
        return 0

    out_dir = args.out or DEFAULT_OUT / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    def go(url: str) -> int:
        client = RunsClient(url, timeout_s=args.timeout, log=_say)
        try:
            try:
                served = client.served()
            except httpx.HTTPError as exc:
                _say(f"error: cannot list the target's models at {url}: {exc}")
                return 2
            models = choose_models(served, _csv(args.models))
            agents = choose_agents(served, models, _agents(args.agents))
            cases, combo_skips = plan_cases(tasks, agents, models, served)
            _say(f"{len(cases)} cases: {len(tasks)} tasks x agents {agents} x models {models}")
            for line in _estimate(cases, args.prices):
                _say(line)
            if mode != "stub" and not args.yes:
                if not sys.stdin.isatty():
                    _say("Real models spend money: pass --yes to run without a prompt.")
                    return 2
                if input("Run them? [y/N] ").strip().lower() not in ("y", "yes"):
                    return 1
            results: dict[str, Any] = {
                "version": 1,
                "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "finished_at": None,
                "commit": _git_commit(),
                "target": {
                    "url": url,
                    "mode": mode,
                    "served": served.models,
                    "default_model": served.default_model,
                    "tools": sorted(tools),
                },
                "selection": {
                    "tasks": [t.id for t in tasks],
                    "agents": agents,
                    "models": models,
                },
                "tasks": {t.id: task_json(t) for t in tasks},
                "skipped": [*task_skips, *combo_skips],
                "cases": [],
            }
            run_cases(client, cases, results, out_dir, prices)
            return 0
        finally:
            client.close()

    try:
        if mode == "url":
            return go(args.url or "http://127.0.0.1:8000")
        env = STUB_ENV if mode == "stub" else real_env(agents=args.serve_agents, env_file=env_file)
        _say("Starting agent-py…")
        with local_agent_py(env, log_path=out_dir / "agent-py.log") as url:
            return go(url)
    except KeyboardInterrupt:
        _say("Interrupted — the reports cover the cases that finished.")
        return 130
