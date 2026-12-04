"""The evaluation's output: transcripts, the summary table, the raw JSON.

Everything here renders from `results.json`'s plain data, so a finished
evaluation can be rendered again (`--report DIR`, e.g. with a price map
added later) without running anything.

Layout of an output directory:

    results.json              every case: selection, measurements, turns, runs
    summary.md                tasks x (agent · model): outcome, time, tokens, steps; totals
    by-task/<task>.md         one task, every case's answer one after another
    transcripts/<case>.md     one case: user messages, answers, each run's trace
    events/<case>.jsonl       every AG-UI event received, with its arrival time
    agent-py.log              the server's output (`--serve` / `--stub` only)

**Cost** is computed only from a price map the user supplies (`--prices
FILE`): the catalog has no prices and this script never assumes any. The
file is JSON, US$ per million tokens, keyed by the model name a usage row
carries (as the transcripts show it) or by the catalog id of the case's
model (used for any row without a price of its own):

    {"anthropic/claude-haiku-4.5": {"input": 1.0, "output": 5.0,
                                    "cachedInput": 0.1, "cacheWriteInput": 1.25}}

`cachedInput` / `cacheWriteInput` are optional (default: the `input`
price). Without a usable price, or when input tokens weren't reported, the
cost is n/a; when some run reported no usage, it is a lower bound (≥).
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "Prices",
    "case_cost",
    "case_slug",
    "load_prices",
    "render_by_task",
    "render_summary",
    "render_transcript",
    "token_cells",
    "write_reports",
]

Prices = Mapping[str, Mapping[str, float]]

_PRICE_KEYS = frozenset({"input", "output", "cachedInput", "cacheWriteInput"})


def load_prices(path: Path) -> dict[str, dict[str, float]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: a JSON object of model → prices")
    out: dict[str, dict[str, float]] = {}
    for model, entry in raw.items():
        if not isinstance(entry, dict) or set(entry) - _PRICE_KEYS:
            raise ValueError(f"{path}: {model}: keys are {sorted(_PRICE_KEYS)}")
        if "input" not in entry or "output" not in entry:
            raise ValueError(f"{path}: {model}: needs `input` and `output` ($/MTok)")
        prices: dict[str, float] = {}
        for k, v in entry.items():
            if isinstance(v, bool) or not isinstance(v, int | float) or v < 0:
                raise ValueError(f"{path}: {model}.{k}: a non-negative number")
            prices[k] = float(v)
        out[str(model)] = prices
    return out


def case_slug(task: str, agent: str, model: str) -> str:
    safe = "".join(c if c.isalnum() or c in ".-" else "_" for c in model)
    return f"{task}__{agent}__{safe}"


# --- numbers --------------------------------------------------------------------------


def _n(value: int) -> str:
    return f"{value:,}"


def token_cells(tokens: Mapping[str, Any]) -> tuple[str, str]:
    """`(input, output)` as shown: a number, `≥N` when some run reported
    no usage (a pause, a cancel, a cut-off stream), `n/a` when it can't be
    told (no usage at all; input missing from the provider's report)."""
    if tokens.get("no_usage"):
        return "n/a", "n/a"
    partial = int(tokens.get("partial_runs") or 0) > 0
    mark = "≥" if partial else ""
    inp = tokens.get("input_tokens")
    out = tokens.get("output_tokens")
    in_cell = "n/a" if inp is None else f"{mark}{_n(int(inp))}"
    out_cell = "n/a" if out is None else f"{mark}{_n(int(out))}"
    return in_cell, out_cell


def case_cost(case: Mapping[str, Any], prices: Prices | None) -> tuple[float | None, bool]:
    """`(dollars, is_lower_bound)`; None when it can't be computed."""
    if not prices:
        return None, False
    tokens = case["measures"]["tokens"]
    if tokens.get("no_usage") or tokens.get("input_unreported"):
        return None, False
    total = 0.0
    for model, row in (tokens.get("by_model") or {}).items():
        price = prices.get(model) or prices.get(case["model"])
        if price is None:
            return None, False
        cached = int(row.get("cachedInputTokens") or 0)
        written = int(row.get("cacheWriteInputTokens") or 0)
        plain = max(0, int(row.get("inputTokens") or 0) - cached - written)
        total += (
            plain * price["input"]
            + cached * price.get("cachedInput", price["input"])
            + written * price.get("cacheWriteInput", price["input"])
            + int(row.get("outputTokens") or 0) * price["output"]
        ) / 1_000_000
    return total, int(tokens.get("partial_runs") or 0) > 0


def _money(value: float | None, lower: bool) -> str:
    if value is None:
        return "n/a"
    return f"{'≥' if lower else ''}${value:.4f}"


def _secs(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}… [{len(text) - limit:,} more characters]"


def _fence(text: str, lang: str = "") -> str:
    fence = "```"
    while fence in text:
        fence += "`"
    return f"{fence}{lang}\n{text}\n{fence}"


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines()) or ">"


def _pretty_json(raw: str) -> tuple[str, str]:
    try:
        return json.dumps(json.loads(raw), indent=2, ensure_ascii=False), "json"
    except (json.JSONDecodeError, ValueError):
        return raw, ""


def _combo(agent: str, model: str) -> str:
    return f"{agent} · {model}"


# --- a transcript ---------------------------------------------------------------------


def _measures_table(m: Mapping[str, Any], case: Mapping[str, Any], prices: Prices | None) -> str:
    tokens = m["tokens"]
    tin, tout = token_cells(tokens)
    cost, lower = case_cost(case, prices)
    tools = ", ".join(f"{k} x{v}" for k, v in sorted(m["tools"].items())) or "none"
    rows = [
        ("Outcome", m["outcome"]),
        ("Wall time", f"{_secs(m['wall_s'])} s"),
        ("Time to first token", f"{_secs(m['ttft_s'])} s"),
        ("Runs", f"{m['runs']} ({m['resumes']} resumes) over {m['turns']} turn(s)"),
        ("Model steps", f"{m['model_steps']} (+{m['answer_steps']} answer steps)"),
        ("Tool calls", f"{m['tool_calls']} ({tools}); {m['tool_errors']} errors"),
        ("Sub-agents / plan updates", f"{m['subagents']} / {m['plan_updates']}"),
        ("Tokens in / out", f"{tin} / {tout}"),
        (
            "Cached / cache-write input",
            f"{_n(tokens['cached_input_tokens'])} / {_n(tokens['cache_write_input_tokens'])}",
        ),
        ("Cost", _money(cost, lower) if prices else "n/a (no price map)"),
    ]
    by_model = tokens.get("by_model") or {}
    if by_model:
        rows.append(
            (
                "Usage by model",
                "; ".join(
                    f"{k}: {_n(v['inputTokens'])} in / {_n(v['outputTokens'])} out"
                    for k, v in by_model.items()
                ),
            )
        )
    out = ["| Measure | Value |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)]
    notes = _token_notes(tokens)
    if notes:
        out.append("")
        out.extend(f"- {n}" for n in notes)
    return "\n".join(out)


def _token_notes(tokens: Mapping[str, Any]) -> list[str]:
    notes = []
    partial = int(tokens.get("partial_runs") or 0)
    paused = int(tokens.get("paused_runs") or 0)
    if tokens.get("no_usage"):
        notes.append("No run reported token usage.")
    elif partial:
        why = f"{paused} paused" if paused else ""
        if partial > paused:
            why += (", " if why else "") + f"{partial - paused} cancelled, cut off or uncounted"
        notes.append(
            f"{partial} run(s) reported no usage ({why}; agent-py reports none for a pause), "
            "so the totals are lower bounds (≥)."
        )
    if tokens.get("input_unreported"):
        notes.append(
            "Input tokens n/a: a run reported output tokens but no input tokens — the harness "
            "never saw them (the `deep` agent reads usage only from the provider's "
            "`message_delta`; a provider that sends input tokens only in `message_start` shows 0)."
        )
    return notes


def _trace(segment: Mapping[str, Any], calls: Mapping[str, Mapping[str, Any]], trim: int) -> str:
    out: list[str] = []
    for item in segment["fold"]["trace"]:
        kind = item["kind"]
        if kind == "text":
            out.append(f"**Text**\n\n{_quote(item['text'])}")
        elif kind == "reasoning":
            out.append(
                "<details><summary>Reasoning</summary>\n\n"
                f"{_fence(_trim(item['text'], trim))}\n\n</details>"
            )
        elif kind == "tool_call":
            call = calls.get(item["toolCallId"], {})
            args, lang = _pretty_json(str(call.get("args") or ""))
            out.append(
                f"**Tool call** `{item['name']}` (`{item['toolCallId']}`)\n\n{_fence(_trim(args, trim), lang)}"
            )
        elif kind == "tool_result":
            call = calls.get(item["toolCallId"], {})
            result, lang = _pretty_json(str(call.get("result") or ""))
            err = " — **error**" if call.get("is_error") else ""
            out.append(
                f"**Tool result** `{item['name']}` (`{item['toolCallId']}`){err}\n\n"
                f"{_fence(_trim(result, trim), lang)}"
            )
        elif kind == "plan":
            lines = [f"- [{i.get('status', '?')}] {i.get('text', '')}" for i in item["items"]]
            out.append("**Plan**\n\n" + ("\n".join(lines) or "(empty)"))
        elif kind == "subagent_start":
            goal = f": {item['subgoal']}" if item.get("subgoal") else ""
            out.append(f"**Sub-agent started** `{item.get('name')}` ({item.get('id')}){goal}")
        elif kind == "subagent_end":
            out.append(f"**Sub-agent finished** ({item.get('id')})")
        elif kind == "step_error":
            out.append(f"**Step error** {item.get('message')}")
        elif kind == "activity":
            out.append(f"*(activity: {item.get('activityType')})*")
        else:
            out.append(f"*({kind})*")
    return "\n\n".join(out) if out else "*(no events)*"


def _segment_header(i: int, seg: Mapping[str, Any]) -> str:
    fold = seg["fold"]
    label = "resume" if seg.get("previous_run_id") else "start"
    status = seg["status"]
    bits = [
        f"run `{fold.get('run_id')}`",
        f"{_secs(seg['wall_s'])} s",
        f"TTFT {_secs(fold.get('ttft_s'))} s",
        f"{fold['model_steps']} model steps",
        status,
    ]
    if fold.get("routed_model"):
        bits.append(f"routed to {fold['routed_model']}")
    if seg.get("rejoins"):
        bits.append(f"rejoined {seg['rejoins']}x")
    return f"#### Run {i + 1} ({label}) — " + " · ".join(bits)


def render_transcript(
    case: Mapping[str, Any], task: Mapping[str, Any], *, prices: Prices | None, trim: int = 1500
) -> str:
    m = case["measures"]
    out = [
        f"# {task['title']} — `{case['agent']}` on `{case['model']}`",
        "",
        f"Task `{case['task']}` ({task['kind']}) · started {case.get('started_at', '?')}",
        "",
        "**What a good answer looks like** (for the reader; not graded):",
        "",
        _quote(task["good_answer"]),
        "",
        "## Measurements",
        "",
        _measures_table(m, case, prices),
    ]
    for turn in case["turns"]:
        out += ["", f"## Turn {turn['index'] + 1}", "", "**User**", "", _quote(turn["user"])]
        out += ["", "**Answer** (the turn's text, as the browser holds it)", ""]
        out.append(_quote(turn["answer"]) if turn["answer"] else "*(no text)*")
        if turn.get("unanswered"):
            out += ["", "*Still waiting on a question when the resume cap was reached.*"]
        calls: dict[str, Mapping[str, Any]] = {}
        for seg in turn["segments"]:
            for c in [*seg["fold"]["tool_calls"], *seg["fold"]["foreign_results"]]:
                prior = calls.get(c["tool_call_id"])
                merged = dict(prior or {})
                for k, v in c.items():
                    if v or k not in merged:
                        merged[k] = v
                calls[c["tool_call_id"]] = merged
        out += ["", "### Trace"]
        for i, seg in enumerate(turn["segments"]):
            out += ["", _segment_header(i, seg), ""]
            if seg.get("refused_code"):
                out.append(f"Refused: `{seg['refused_code']}` — {seg.get('refused_message') or ''}")
                continue
            if seg.get("answers"):
                out += [
                    "Answers sent:",
                    "",
                    _fence(json.dumps(seg["answers"], indent=2), "json"),
                    "",
                ]
            out.append(_trace(seg, calls, trim))
            fold = seg["fold"]
            if fold["outcome"] == "interrupted":
                asked = [
                    f"- `{i.get('reason')}` {i.get('message') or ''} "
                    f"(tool `{(i.get('metadata') or {}).get('hummingbird', {}).get('tool', '?')}`)"
                    for i in fold["interrupts"]
                ]
                out += ["", "**Paused on**", "", *asked]
            if fold["outcome"] == "failed":
                out += [
                    "",
                    f"**Failed** `{fold.get('error_code')}`: {fold.get('error_message') or ''}",
                ]
            if seg.get("client_error"):
                out += ["", f"**Client** {seg['client_error']}"]
            if fold.get("unknown_events"):
                out += ["", f"*Unrecognised events:* {fold['unknown_events']}"]
    return "\n".join(out) + "\n"


# --- per task: every case's answer ----------------------------------------------------


def render_by_task(
    task: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], *, prices: Prices | None
) -> str:
    out = [
        f"# {task['title']} (`{task['id']}`)",
        "",
        f"Kind: {task['kind']}",
        "",
        "**What a good answer looks like** (for the reader; not graded):",
        "",
        _quote(task["good_answer"]),
    ]
    for i, user in enumerate(task["turns"]):
        out += ["", f"**Turn {i + 1} — user**", "", _quote(user)]
    for case in cases:
        m = case["measures"]
        tin, tout = token_cells(m["tokens"])
        out += [
            "",
            f"## `{case['agent']}` · `{case['model']}`",
            "",
            f"{m['outcome']} · {_secs(m['wall_s'])} s · TTFT {_secs(m['ttft_s'])} s · "
            f"{m['model_steps']} steps · {m['tool_calls']} tool calls · tokens {tin} / {tout} · "
            f"[transcript](../{case['transcript']})",
        ]
        for turn in case["turns"]:
            out += ["", f"**Turn {turn['index'] + 1}**", ""]
            out.append(_quote(turn["answer"]) if turn["answer"] else "*(no text)*")
    return "\n".join(out) + "\n"


# --- the summary ----------------------------------------------------------------------


def _table(
    tasks: Sequence[str],
    combos: Sequence[tuple[str, str]],
    cell: Any,
) -> str:
    head = "| Task | " + " | ".join(_combo(a, m) for a, m in combos) + " |"
    sep = "|---|" + "---|" * len(combos)
    rows = [f"| `{t}` | " + " | ".join(cell(t, a, m) for a, m in combos) + " |" for t in tasks]
    return "\n".join([head, sep, *rows])


def render_summary(results: Mapping[str, Any], *, prices: Prices | None) -> str:
    cases = results["cases"]
    index = {(c["task"], c["agent"], c["model"]): c for c in cases}
    skipped = {(s["task"], s["agent"], s["model"]): s["reason"] for s in results.get("skipped", [])}
    tasks = [t for t in results["selection"]["tasks"]]
    combos = [
        (a, m) for m in results["selection"]["models"] for a in results["selection"]["agents"]
    ]
    combos = [
        (a, m)
        for a, m in combos
        if any((t, a, m) in index for t in tasks) or any((t, a, m) in skipped for t in tasks)
    ]

    def get(t: str, a: str, m: str) -> Mapping[str, Any] | None:
        return index.get((t, a, m))

    def missing(t: str, a: str, m: str) -> str:
        reason = skipped.get((t, a, m))
        return f"*{reason}*" if reason else "—"

    def outcome(t: str, a: str, m: str) -> str:
        c = get(t, a, m)
        return f"[{c['measures']['outcome']}]({c['transcript']})" if c else missing(t, a, m)

    def timing(t: str, a: str, m: str) -> str:
        c = get(t, a, m)
        if not c:
            return missing(t, a, m)
        return f"{_secs(c['measures']['wall_s'])} / {_secs(c['measures']['ttft_s'])}"

    def tokens(t: str, a: str, m: str) -> str:
        c = get(t, a, m)
        if not c:
            return missing(t, a, m)
        tin, tout = token_cells(c["measures"]["tokens"])
        return f"{tin} / {tout}"

    def steps(t: str, a: str, m: str) -> str:
        c = get(t, a, m)
        if not c:
            return missing(t, a, m)
        ms = c["measures"]
        extra = ""
        if ms["subagents"]:
            extra += f" · {ms['subagents']} sub"
        if ms["plan_updates"]:
            extra += f" · planx{ms['plan_updates']}"
        if ms["resumes"]:
            extra += f" · {ms['resumes']} resume"
        return f"{ms['model_steps']} / {ms['tool_calls']}{extra}"

    def cost(t: str, a: str, m: str) -> str:
        c = get(t, a, m)
        return _money(*case_cost(c, prices)) if c else missing(t, a, m)

    target = results["target"]
    out = [
        "# Harness evaluation",
        "",
        f"Started {results['started_at']} · finished {results.get('finished_at') or '(unfinished)'} · "
        f"target {target['url']} ({target['mode']})",
        "",
        f"{len(cases)} case(s) run, {len(results.get('skipped', []))} skipped. Quality is the "
        "reader's call: read [`by-task/`](by-task/) (every case's answer side by side) or the "
        "transcripts linked below. Nothing here is graded automatically.",
        "",
        "## Outcome",
        "",
        _table(tasks, combos, outcome),
        "",
        "## Wall time / time to first token (s)",
        "",
        _table(tasks, combos, timing),
        "",
        "## Tokens in / out",
        "",
        "`≥` — some run reported no usage (a paused, cancelled or cut-off run reports none), so "
        "the number is a lower bound. `n/a` — not reported (no usage at all, or output without "
        "input: see the notes).",
        "",
        _table(tasks, combos, tokens),
        "",
        "## Model steps / tool calls",
        "",
        _table(tasks, combos, steps),
    ]
    if prices:
        out += ["", "## Cost (US$, from the supplied price map)", "", _table(tasks, combos, cost)]
    out += ["", "## Totals per agent · model", "", _totals(cases, combos, prices)]
    notes = _summary_notes(results)
    if notes:
        out += ["", "## Notes", "", *(f"- {n}" for n in notes)]
    out += ["", "## Tasks", ""]
    for tid in tasks:
        t = results["tasks"][tid]
        out.append(f"- [`{tid}`](by-task/{tid}.md) — {t['title']} ({t['kind']})")
    return "\n".join(out) + "\n"


def _totals(
    cases: Sequence[Mapping[str, Any]], combos: Sequence[tuple[str, str]], prices: Prices | None
) -> str:
    head = "| Agent · model | Cases | Succeeded | Wall total (s) | Wall median (s) | TTFT median (s) | Tokens in / out | Steps | Tool calls |"
    sep = "|---|---|---|---|---|---|---|---|---|"
    if prices:
        head += " Cost |"
        sep += "---|"
    rows = [head, sep]
    for a, m in combos:
        mine = [c for c in cases if c["agent"] == a and c["model"] == m]
        if not mine:
            continue
        ms = [c["measures"] for c in mine]
        walls = [x["wall_s"] for x in ms]
        ttfts = [x["ttft_s"] for x in ms if x["ttft_s"] is not None]
        tin, tout = _sum_tokens([x["tokens"] for x in ms])
        row = (
            f"| {_combo(a, m)} | {len(ms)} | {sum(1 for x in ms if x['outcome'].startswith('succeeded'))} "
            f"| {sum(walls):.1f} | {statistics.median(walls):.1f} "
            f"| {_secs(statistics.median(ttfts) if ttfts else None)} | {tin} / {tout} "
            f"| {sum(x['model_steps'] for x in ms)} | {sum(x['tool_calls'] for x in ms)} |"
        )
        if prices:
            costs = [case_cost(c, prices) for c in mine]
            if any(v is None for v, _ in costs):
                row += " n/a |"
            else:
                row += f" {_money(sum(v or 0.0 for v, _ in costs), any(lb for _, lb in costs))} |"
        rows.append(row)
    return "\n".join(rows)


def _sum_tokens(all_tokens: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    if any(t.get("no_usage") for t in all_tokens) and all(t.get("no_usage") for t in all_tokens):
        return "n/a", "n/a"
    partial = any(int(t.get("partial_runs") or 0) or t.get("no_usage") for t in all_tokens)
    mark = "≥" if partial else ""
    inp = (
        None
        if any(t.get("input_tokens") is None and not t.get("no_usage") for t in all_tokens)
        else sum(int(t.get("input_tokens") or 0) for t in all_tokens)
    )
    out = sum(int(t.get("output_tokens") or 0) for t in all_tokens)
    return ("n/a" if inp is None else f"{mark}{_n(inp)}"), f"{mark}{_n(out)}"


def _summary_notes(results: Mapping[str, Any]) -> list[str]:
    notes: list[str] = []
    cases = results["cases"]
    if any(int(c["measures"]["tokens"].get("paused_runs") or 0) for c in cases):
        notes.append(
            "Paused runs report no token usage (agent-py's interrupted outcome carries none), "
            "so a case that paused shows a lower bound (≥): the tokens of the model calls "
            "before each pause are missing."
        )
    if any(c["measures"]["tokens"].get("no_usage") for c in cases):
        notes.append(
            "Some cases reported no token usage at all (n/a) — the stub harness, for one, reports none."
        )
    unreported = sorted(
        {
            f"{c['agent']} · {c['model']}"
            for c in cases
            if c["measures"]["tokens"].get("input_unreported")
        }
    )
    if unreported:
        notes.append(
            "Input tokens not reported for "
            + ", ".join(unreported)
            + ": a run reported output tokens with zero input. The `deep` agent reads usage only "
            "from the provider's `message_delta` (langchain-anthropic #42045), so a provider "
            "that reports input tokens only in `message_start` shows 0 — shown as n/a."
        )
    notes.append(
        "Usage includes the follow-up-suggestion call each successful turn makes on the deploy's "
        "default model (a row of its own in the transcripts' 'Usage by model')."
    )
    for tid, t in results["tasks"].items():
        for need in t.get("needs") or []:
            mine = [c for c in cases if c["task"] == tid]
            if mine and not any(c["measures"]["tools"].get(need) for c in mine):
                notes.append(
                    f"`{tid}` needs `{need}`, and no case called it — check the deploy offers it "
                    "(e.g. `webSearch` needs `TAVILY_API_KEY`)."
                )
    for s in results.get("skipped", []):
        if s["agent"] == "*":
            notes.append(f"`{s['task']}` skipped: {s['reason']}.")
    return notes


# --- writing --------------------------------------------------------------------------


def write_reports(out_dir: Path, results: Mapping[str, Any], *, prices: Prices | None) -> None:
    (out_dir / "transcripts").mkdir(parents=True, exist_ok=True)
    (out_dir / "by-task").mkdir(parents=True, exist_ok=True)
    for case in results["cases"]:
        task = results["tasks"][case["task"]]
        (out_dir / case["transcript"]).write_text(
            render_transcript(case, task, prices=prices), encoding="utf-8"
        )
    for tid in results["selection"]["tasks"]:
        mine = [c for c in results["cases"] if c["task"] == tid]
        (out_dir / "by-task" / f"{tid}.md").write_text(
            render_by_task(results["tasks"][tid], mine, prices=prices), encoding="utf-8"
        )
    (out_dir / "summary.md").write_text(render_summary(results, prices=prices), encoding="utf-8")
