"""What one run's stream says, and a case's measurements over its runs.

A **segment** is one run: one `POST /v1/runs` stream (plus any rejoin of
it). A **turn** is one user message and every run it took — the first,
then one resume per pause (`RUN_EVENTS.md` § 4.2). A **case** is a task
on one agent and one model: its turns in order.

`SegmentFolder` reads a segment's AG-UI events as they arrive (pure: no
I/O, the caller passes each event's arrival time) and keeps what the
transcript and the measurements need — the text, reasoning, tool calls
and results, plan / sub-agent events, steps, the closing outcome and its
usage. `measure_case` sums a case's segments.

**How things are counted** (agent-agnostic — every harness's run is
encoded the same way, RUN_EVENTS.md § 3):

* *model steps* — `STEP_STARTED` … `STEP_FINISHED` spans with model output
  (text, reasoning or a tool call) or with nothing at all. A resume run's
  first step carries only the answers' `TOOL_CALL_RESULT`s, no model call
  (§ 4.2); it is an *answer step*, counted apart.
* *tool calls* — `TOOL_CALL_START`s, by name (`askUser` / `renderUI`
  included: they are calls the model made).
* *time to first token* — from the turn's first request to its first
  non-empty `TEXT_MESSAGE_CONTENT`, counting only time spent in its runs'
  streams (not the moments between a pause and its resume).
* *tokens* — the closing event's `usage` rows, summed. Caveats, each
  flagged rather than shown as a misleading number:
  - a run that ends **interrupted** (or cancelled, or without a closing
    event) reports no usage at all — agent-py's `Interrupted` outcome
    carries none — so a case with pauses has *at least* the tokens shown;
  - a row with output tokens but **no input tokens** means the harness
    never saw them (the `deep` agent reads usage only from the provider's
    `message_delta`, so a provider that reports input tokens only in
    `message_start` shows 0 — langchain-anthropic #42045): input is n/a;
  - the rows include the follow-up-suggestion call (the deploy's default
    model), which is part of what a turn costs.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

__all__ = [
    "CaseMeasures",
    "SegmentFold",
    "SegmentFolder",
    "SegmentOutcome",
    "SegmentRecord",
    "TokenTotals",
    "ToolCallRecord",
    "TurnRecord",
    "fold_events",
    "measure_case",
    "segment_status",
    "sum_usage",
    "turn_status",
]

SegmentOutcome = Literal[
    "succeeded",
    "interrupted",
    "cancelled",
    "failed",
    "incomplete",  # the stream ended without a closing event
]

_PLAN = "hummingbird.plan"
_ROUTED_MODEL = "hummingbird.routed_model"
_STEP_ERROR = "hummingbird.step_error"
_INTERRUPT_PENDING = "hummingbird.interrupt_pending"
_COMPACTED = "hummingbird.context_compacted"
_REWIND = "hummingbird.rewind"

# Events every stream carries that need no handling beyond their place.
_FRAMING = frozenset(
    {
        "RUN_STARTED",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_END",
        "REASONING_START",
        "REASONING_END",
        "REASONING_MESSAGE_START",
        "REASONING_MESSAGE_END",
        "TOOL_CALL_END",
    }
)


@dataclass
class ToolCallRecord:
    """One tool call: its input as streamed, and its result once a
    `TOOL_CALL_RESULT` names it (in this run, or a resume's first step)."""

    tool_call_id: str
    name: str
    args: str = ""
    result: str | None = None
    is_error: bool = False


@dataclass
class SegmentFold:
    """What one run's stream said. JSON-able (`dataclasses.asdict`)."""

    run_id: str | None = None
    outcome: SegmentOutcome = "incomplete"
    error_code: str | None = None
    error_message: str | None = None
    stopped_at: str | None = None
    result_text: str | None = None
    text: str = ""
    """Every text block of the run, in order, blank-line separated."""
    reasoning: str = ""
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    """Calls this run started."""
    foreign_results: list[ToolCallRecord] = field(default_factory=list)
    """Results for calls an earlier run started (a resume's answers)."""
    interrupts: list[dict[str, Any]] = field(default_factory=list)
    usage: list[dict[str, Any]] = field(default_factory=list)
    model_steps: int = 0
    answer_steps: int = 0
    subagents: int = 0
    plan_updates: int = 0
    plan: list[dict[str, Any]] | None = None
    routed_model: str | None = None
    step_errors: list[str] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    """The run in order, for the transcript: `{kind, …}` items — `text`,
    `reasoning`, `tool_call`, `tool_result`, `plan`, `subagent_start`,
    `subagent_end`, `step_error`, `compacted`, `rewind`."""
    ttft_s: float | None = None
    """Seconds from the request to the first text delta, if any."""
    first_event_s: float | None = None
    last_event_s: float | None = None
    last_cursor: str | None = None
    event_count: int = 0
    unknown_events: dict[str, int] = field(default_factory=dict)


class SegmentFolder:
    """Feed it `(seconds since the request, cursor, event)` in order."""

    def __init__(self) -> None:
        self.fold = SegmentFold()
        self._calls: dict[str, ToolCallRecord] = {}
        self._open: Literal["text", "reasoning"] | None = None
        self._buf: list[str] = []
        self._text_blocks: list[str] = []
        self._reasoning_blocks: list[str] = []
        self._step_open = False
        self._step_output = False
        self._step_result = False
        self._unknown: Counter[str] = Counter()

    # --- feeding --------------------------------------------------------------------

    def feed(self, t: float, cursor: str | None, event: dict[str, Any]) -> None:
        f = self.fold
        f.event_count += 1
        if f.first_event_s is None:
            f.first_event_s = t
        f.last_event_s = t
        if cursor is not None:
            f.last_cursor = cursor
        kind = event.get("type")
        if kind == "TEXT_MESSAGE_CONTENT":
            delta = _str(event.get("delta"))
            if delta:
                self._append("text", delta)
                self._step_output = True
                if f.ttft_s is None:
                    f.ttft_s = t
            return
        if kind == "REASONING_MESSAGE_CONTENT":
            delta = _str(event.get("delta"))
            if delta:
                self._append("reasoning", delta)
                self._step_output = True
            return
        if kind in ("TEXT_MESSAGE_END", "REASONING_MESSAGE_END"):
            self._close()
            return
        if kind == "RUN_STARTED":
            f.run_id = _str(event.get("runId")) or f.run_id
            return
        if kind in _FRAMING:
            return
        self._close()
        if kind == "STEP_STARTED":
            self._end_step()
            self._step_open, self._step_output, self._step_result = True, False, False
        elif kind == "STEP_FINISHED":
            self._end_step()
        elif kind == "TOOL_CALL_START":
            call_id = _str(event.get("toolCallId")) or f"call-{len(self._calls)}"
            record = ToolCallRecord(call_id, _str(event.get("toolCallName")) or "?")
            self._calls[call_id] = record
            f.tool_calls.append(record)
            f.trace.append({"kind": "tool_call", "toolCallId": call_id, "name": record.name})
            self._step_output = True
        elif kind == "TOOL_CALL_ARGS":
            call = self._calls.get(_str(event.get("toolCallId")) or "")
            if call is not None:
                call.args += _str(event.get("delta")) or ""
        elif kind == "TOOL_CALL_RESULT":
            self._tool_result(event)
        elif kind == "ACTIVITY_SNAPSHOT":
            self._activity(event)
        elif kind == "SUBAGENT_STARTED":
            f.subagents += 1
            meta = event.get("metadata")
            hb = meta.get("hummingbird") if isinstance(meta, dict) else None
            f.trace.append(
                {
                    "kind": "subagent_start",
                    "id": event.get("subagentRunId"),
                    "name": event.get("name"),
                    "subgoal": hb.get("subgoal") if isinstance(hb, dict) else None,
                }
            )
        elif kind == "SUBAGENT_FINISHED":
            f.trace.append({"kind": "subagent_end", "id": event.get("subagentRunId")})
        elif kind == "CUSTOM":
            self._custom(event)
        elif kind == "RUN_FINISHED":
            self._finished(event)
        elif kind == "RUN_ERROR":
            f.outcome = "failed"
            f.error_code = _str(event.get("code")) or "unknown"
            f.error_message = _str(event.get("message"))
            f.usage = _usage_rows(event.get("usage"))
        elif kind == "MESSAGES_SNAPSHOT":
            f.trace.append({"kind": "snapshot"})
        else:
            self._unknown[str(kind)] += 1

    def finish(self) -> SegmentFold:
        """The stream ended (or was abandoned): close what is open."""
        self._close()
        self._end_step()
        f = self.fold
        f.text = "\n\n".join(b for b in self._text_blocks if b)
        f.reasoning = "\n\n".join(b for b in self._reasoning_blocks if b)
        f.unknown_events = dict(self._unknown)
        return f

    # --- helpers --------------------------------------------------------------------

    def _append(self, kind: Literal["text", "reasoning"], delta: str) -> None:
        if self._open != kind:
            self._close()
            self._open = kind
        self._buf.append(delta)

    def _close(self) -> None:
        if self._open is None:
            return
        block = "".join(self._buf)
        (self._text_blocks if self._open == "text" else self._reasoning_blocks).append(block)
        self.fold.trace.append({"kind": self._open, "text": block})
        self._open, self._buf = None, []

    def _end_step(self) -> None:
        if not self._step_open:
            return
        if not self._step_output and self._step_result:
            self.fold.answer_steps += 1
        else:
            self.fold.model_steps += 1
        self._step_open = False

    def _tool_result(self, event: dict[str, Any]) -> None:
        f = self.fold
        call_id = _str(event.get("toolCallId")) or "?"
        content = event.get("content")
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        meta = event.get("metadata")
        hb = meta.get("hummingbird") if isinstance(meta, dict) else None
        hb = hb if isinstance(hb, dict) else {}
        is_error = hb.get("isError") is True
        call = self._calls.get(call_id)
        if call is None:
            call = ToolCallRecord(call_id, _str(hb.get("toolName")) or "?")
            f.foreign_results.append(call)
        call.result, call.is_error = text, is_error
        f.trace.append({"kind": "tool_result", "toolCallId": call_id, "name": call.name})
        self._step_result = True

    def _activity(self, event: dict[str, Any]) -> None:
        f = self.fold
        activity = event.get("activityType")
        content = event.get("content")
        if activity == _PLAN and isinstance(content, dict):
            items = content.get("items")
            f.plan = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
            f.plan_updates += 1
            f.trace.append({"kind": "plan", "items": f.plan})
        elif activity == _ROUTED_MODEL and isinstance(content, dict):
            f.routed_model = _str(content.get("model"))
        elif isinstance(activity, str):
            f.trace.append({"kind": "activity", "activityType": activity})

    def _custom(self, event: dict[str, Any]) -> None:
        f = self.fold
        name = event.get("name")
        value = event.get("value")
        if name == _STEP_ERROR and isinstance(value, dict):
            message = _str(value.get("message")) or ""
            f.step_errors.append(message)
            f.trace.append({"kind": "step_error", "message": message})
        elif name == _COMPACTED:
            f.trace.append({"kind": "compacted"})
        elif name == _REWIND:
            f.trace.append({"kind": "rewind"})
        elif name == _INTERRUPT_PENDING:
            pass  # the closing RUN_FINISHED is the authority (§ 4)
        else:
            self._unknown[f"CUSTOM {name}"] += 1

    def _finished(self, event: dict[str, Any]) -> None:
        f = self.fold
        outcome = event.get("outcome")
        kind = outcome.get("type") if isinstance(outcome, dict) else "success"
        f.usage = _usage_rows(event.get("usage"))
        if kind == "interrupt":
            f.outcome = "interrupted"
            raw = outcome.get("interrupts") if isinstance(outcome, dict) else None
            f.interrupts = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
        elif kind == "cancelled":
            f.outcome = "cancelled"
        else:
            f.outcome = "succeeded"
            result = event.get("result")
            if isinstance(result, dict):
                f.result_text = _str(result.get("text"))
                f.stopped_at = _str(result.get("stoppedAt"))


def fold_events(events: list[tuple[float, str | None, dict[str, Any]]]) -> SegmentFold:
    folder = SegmentFolder()
    for t, cursor, event in events:
        folder.feed(t, cursor, event)
    return folder.finish()


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _usage_rows(raw: object) -> list[dict[str, Any]]:
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- Tokens ---------------------------------------------------------------------------


@dataclass
class TokenTotals:
    """Token counts summed over runs. `input_tokens` is None when it can't
    be told (some run reported output but no input); `partial_runs` counts
    runs that reported nothing — the totals are then lower bounds — of
    which `paused_runs` ended interrupted (agent-py reports no usage for a
    pause)."""

    input_tokens: int | None = 0
    output_tokens: int | None = 0
    cached_input_tokens: int = 0
    cache_write_input_tokens: int = 0
    reasoning_tokens: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)
    partial_runs: int = 0
    paused_runs: int = 0
    input_unreported: bool = False
    no_usage: bool = False
    """No run of the case reported any usage at all."""


def sum_usage(runs: list[tuple[SegmentOutcome, list[dict[str, Any]]]]) -> TokenTotals:
    """Each run's `(outcome, usage rows)` → totals with the caveat flags."""
    totals = TokenTotals()
    seen_any = False
    inp, out = 0, 0
    for outcome, rows in runs:
        if not rows:
            # An interrupted / cancelled / cut-off run never reports usage; a
            # finished one without rows reported none (the stub, or a harness
            # that doesn't count): either way the totals miss it.
            totals.partial_runs += 1
            totals.paused_runs += outcome == "interrupted"
            continue
        seen_any = True
        for row in rows:
            i = _int(row.get("inputTokens"))
            o = _int(row.get("outputTokens"))
            if (o or 0) > 0 and not i:
                totals.input_unreported = True
            inp += i or 0
            out += o or 0
            totals.cached_input_tokens += _int(row.get("cachedInputTokens")) or 0
            totals.cache_write_input_tokens += _int(row.get("cacheWriteInputTokens")) or 0
            totals.reasoning_tokens += _int(row.get("reasoningTokens")) or 0
            model = _str(row.get("model")) or "?"
            per = totals.by_model.setdefault(
                model,
                {
                    "inputTokens": 0,
                    "outputTokens": 0,
                    "cachedInputTokens": 0,
                    "cacheWriteInputTokens": 0,
                },
            )
            per["inputTokens"] += i or 0
            per["outputTokens"] += o or 0
            per["cachedInputTokens"] += _int(row.get("cachedInputTokens")) or 0
            per["cacheWriteInputTokens"] += _int(row.get("cacheWriteInputTokens")) or 0
    totals.no_usage = not seen_any
    totals.input_tokens = None if (totals.input_unreported or not seen_any) else inp
    totals.output_tokens = None if not seen_any else out
    return totals


# --- A case ---------------------------------------------------------------------------


@dataclass
class CaseMeasures:
    """A case's numbers, summed over every run of every turn."""

    outcome: str
    """`succeeded`, `succeeded (max_steps)`, `failed: <code>` (e.g.
    `failed: max_steps`), `interrupted (unanswered)`, `cancelled`,
    `timeout`, `refused: <code>`, `stream_error`, `incomplete` — with
    `turn N:` in front when a later turn of a multi-turn task is the first
    that didn't succeed."""
    turns: int
    runs: int
    resumes: int
    wall_s: float
    ttft_s: float | None
    model_steps: int
    answer_steps: int
    tool_calls: int
    tool_errors: int
    tools: dict[str, int]
    subagents: int
    plan_updates: int
    tokens: TokenTotals
    answer_chars: int


@dataclass
class SegmentRecord:
    """The client's view of one run: the fold plus what happened around it
    (HTTP status, a refusal, a timeout, a transport error)."""

    fold: SegmentFold
    wall_s: float
    previous_run_id: str | None = None
    http_status: int | None = None
    refused_code: str | None = None
    refused_message: str | None = None
    client_error: str | None = None
    """`timeout` or `stream_error: …` — the client gave up on it."""
    answers: list[dict[str, Any]] = field(default_factory=list)
    """The `resume[]` this run was started with (a resume)."""
    started_at: str = ""
    rejoins: int = 0


@dataclass
class TurnRecord:
    index: int
    user: str
    segments: list[SegmentRecord] = field(default_factory=list)
    unanswered: bool = False
    """It still waited on a question when the resume cap was reached."""

    @property
    def answer(self) -> str:
        """The turn's assistant text as the browser holds it: every run's
        text, the paused run's then each resume's."""
        return "\n\n".join(s.fold.text for s in self.segments if s.fold.text)


def segment_status(seg: SegmentRecord) -> str:
    if seg.refused_code is not None:
        return f"refused: {seg.refused_code}"
    if seg.client_error is not None:
        return "timeout" if seg.client_error == "timeout" else "stream_error"
    f = seg.fold
    if f.outcome == "succeeded":
        return "succeeded (max_steps)" if f.stopped_at == "max_steps" else "succeeded"
    if f.outcome == "failed":
        return f"failed: {f.error_code or 'unknown'}"
    return f.outcome


def turn_status(turn: TurnRecord) -> str:
    if not turn.segments:
        return "not run"
    if turn.unanswered:
        return "interrupted (unanswered)"
    return segment_status(turn.segments[-1])


def measure_case(turns: list[TurnRecord]) -> CaseMeasures:
    segments = [s for t in turns for s in t.segments]
    outcome = "not run"
    for t in turns:
        status = turn_status(t)
        if not status.startswith("succeeded"):
            outcome = status if len(turns) == 1 else f"turn {t.index + 1}: {status}"
            break
        outcome = status
    tools: Counter[str] = Counter()
    errors = 0
    for s in segments:
        for c in s.fold.tool_calls:
            tools[c.name] += 1
        errors += sum(1 for c in [*s.fold.tool_calls, *s.fold.foreign_results] if c.is_error)
    ttft: float | None = None
    if turns and turns[0].segments:
        elapsed = 0.0
        for s in turns[0].segments:
            if s.fold.ttft_s is not None:
                ttft = elapsed + s.fold.ttft_s
                break
            elapsed += s.wall_s
    return CaseMeasures(
        outcome=outcome,
        turns=len(turns),
        runs=len(segments),
        resumes=sum(1 for s in segments if s.previous_run_id is not None),
        wall_s=round(sum(s.wall_s for s in segments), 3),
        ttft_s=None if ttft is None else round(ttft, 3),
        model_steps=sum(s.fold.model_steps for s in segments),
        answer_steps=sum(s.fold.answer_steps for s in segments),
        tool_calls=sum(tools.values()),
        tool_errors=errors,
        tools=dict(tools),
        subagents=sum(s.fold.subagents for s in segments),
        plan_updates=sum(s.fold.plan_updates for s in segments),
        tokens=sum_usage(
            [(s.fold.outcome, s.fold.usage) for s in segments if s.refused_code is None]
        ),
        answer_chars=sum(len(t.answer) for t in turns),
    )
