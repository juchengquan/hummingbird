"""Drive a running agent-py over HTTP, as the browser does.

Every case is anonymous and interactive: `POST /v1/runs` with an AG-UI
`RunAgentInput`, the stream read to its closing event. The browser owns
the history (Q15), so each turn sends every earlier user message and the
assistant's text for it (text only, as `toRunMessages` sends it — no
tool calls). A run that ends `interrupted` is answered by a **new** run on
the same thread (`forwardedProps.previousRunId` + `resume[]`, the same
history and options, the paused run's `X-Run-Token`), until the turn ends
or the task's resume cap is reached (RUN_EVENTS.md § 4.2-4.3).

A `429` start is retried after its `Retry-After`; a stream that breaks is
rejoined from its last cursor (`GET /v1/runs/{id}/events?after=`); a run
past the time limit is cancelled. Nothing else is retried: a refusal or a
failed run is a result.
"""

from __future__ import annotations

import contextlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from .measure import SegmentFolder, SegmentRecord, TurnRecord, segment_status
from .sse import SseParser
from .tasks import NATIVE_AGENT, Task, answer_interrupts, canonical_agent

__all__ = ["CaseRun", "RunsClient", "Served"]

RUN_TOKEN_HEADER = "X-Run-Token"
_CLOSING = frozenset({"RUN_FINISHED", "RUN_ERROR"})
_MAX_429_RETRIES = 6
_MAX_REJOINS = 2
_CANCEL_GRACE_S = 30.0


@dataclass(frozen=True)
class Served:
    """`GET /v1/models`: each served model's agents, and the default."""

    models: dict[str, list[str]]
    default_model: str | None


@dataclass
class CaseRun:
    turns: list[TurnRecord]
    events: list[dict[str, Any]] = field(default_factory=list)
    """Every event received: `{turn, run, t, id, event}` (the raw record)."""


class RunsClient:
    def __init__(
        self,
        base_url: str,
        *,
        http: httpx.Client | None = None,
        timeout_s: float = 900.0,
        log: Callable[[str], None] = lambda _m: None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(
            timeout=httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=30.0)
        )
        self._timeout_s = timeout_s
        self._log = log
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    # --- discovery ----------------------------------------------------------------

    def served(self) -> Served:
        resp = self._http.get(f"{self.base_url}/v1/models")
        resp.raise_for_status()
        body = resp.json()
        models: dict[str, list[str]] = {}
        for m in body.get("models") or []:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                agents = m.get("agents")
                models[m["id"]] = (
                    list(dict.fromkeys(canonical_agent(a) for a in agents if isinstance(a, str)))
                    if isinstance(agents, list)
                    else [NATIVE_AGENT]
                )
        default = body.get("defaultModel")
        return Served(models, default if isinstance(default, str) else None)

    # --- a case ---------------------------------------------------------------------

    def run_case(
        self,
        task: Task,
        *,
        agent: str,
        model: str,
        progress: Callable[[str], None] | None = None,
    ) -> CaseRun:
        say = progress or self._log
        thread_id = str(uuid.uuid4())
        token: str | None = None
        history: list[dict[str, Any]] = []
        case = CaseRun(turns=[])
        for index, user_text in enumerate(task.turns):
            history.append({"id": str(uuid.uuid4()), "role": "user", "content": user_text})
            turn = TurnRecord(index=index, user=user_text)
            case.turns.append(turn)
            fp = task.forwarded(model=model, agent=agent)
            seg, token = self._segment(
                case, index, _body(thread_id, history, fp), token, previous=None, answers=[]
            )
            turn.segments.append(seg)
            say(f"  turn {index + 1}: run 1 {segment_status(seg)} in {seg.wall_s:.1f}s")
            while seg.fold.outcome == "interrupted" and seg.client_error is None:
                if len(turn.segments) - 1 >= task.max_resumes:
                    turn.unanswered = True
                    break
                previous = seg.fold.run_id
                assert previous is not None
                answers = answer_interrupts(seg.fold.interrupts, task.answers)
                body = _body(thread_id, history, {**fp, "previousRunId": previous}, resume=answers)
                seg, token = self._segment(
                    case, index, body, token, previous=previous, answers=answers
                )
                turn.segments.append(seg)
                say(
                    f"  turn {index + 1}: run {len(turn.segments)} (resume) "
                    f"{segment_status(seg)} in {seg.wall_s:.1f}s"
                )
            last = turn.segments[-1]
            if (
                turn.unanswered
                or last.refused_code is not None
                or last.client_error is not None
                or last.fold.outcome != "succeeded"
            ):
                break
            if turn.answer:
                history.append(
                    {"id": str(uuid.uuid4()), "role": "assistant", "content": turn.answer}
                )
        return case

    # --- one run ------------------------------------------------------------------

    def _segment(
        self,
        case: CaseRun,
        turn: int,
        body: dict[str, Any],
        token: str | None,
        *,
        previous: str | None,
        answers: list[dict[str, Any]],
    ) -> tuple[SegmentRecord, str | None]:
        run_id = str(body["runId"])
        folder = SegmentFolder()
        folder.fold.run_id = run_id
        started_at = datetime.now(UTC).isoformat(timespec="seconds")
        t0 = time.monotonic()
        record = SegmentRecord(
            fold=folder.fold,
            wall_s=0.0,
            previous_run_id=previous,
            answers=answers,
            started_at=started_at,
        )

        def feed(event_id: str | None, event: dict[str, Any]) -> None:
            t = time.monotonic() - t0
            folder.feed(t, event_id, event)
            case.events.append(
                {"turn": turn, "run": run_id, "t": round(t, 3), "id": event_id, "event": event}
            )

        headers = {"Accept": "text/event-stream"}
        if token is not None:
            headers[RUN_TOKEN_HEADER] = token
        closed = False
        try:
            for attempt in range(_MAX_429_RETRIES + 1):
                with self._http.stream(
                    "POST", f"{self.base_url}/v1/runs", json=body, headers=headers
                ) as resp:
                    record.http_status = resp.status_code
                    if resp.status_code == 429 and attempt < _MAX_429_RETRIES:
                        wait = _retry_after(resp)
                        self._log(f"  429 rate_limit — waiting {wait:.0f}s")
                        resp.read()
                        self._sleep(wait)
                        continue
                    if resp.status_code != 200:
                        resp.read()
                        code, message = _error_of(resp)
                        record.refused_code, record.refused_message = code, message
                        break
                    token = resp.headers.get(RUN_TOKEN_HEADER, token)
                    closed = self._read(resp, feed, record, run_id, token, t0)
                break
            rejoins = 0
            while (
                not closed
                and record.refused_code is None
                and record.client_error is not None
                and record.client_error.startswith("stream_error")
                and rejoins < _MAX_REJOINS
                and token is not None
            ):
                rejoins += 1
                record.rejoins = rejoins
                record.client_error = None
                closed = self._rejoin(feed, record, run_id, token, t0, folder.fold.last_cursor)
        except KeyboardInterrupt:
            self.cancel(run_id, token)
            raise
        record.wall_s = round(time.monotonic() - t0, 3)
        record.fold = folder.finish()
        return record, token

    def _read(
        self,
        resp: httpx.Response,
        feed: Callable[[str | None, dict[str, Any]], None],
        record: SegmentRecord,
        run_id: str,
        token: str | None,
        t0: float,
    ) -> bool:
        """Read a stream to its end. True when a closing event came."""
        parser = SseParser()
        closed = False
        cancel_sent = False
        try:
            for line in resp.iter_lines():
                message = parser.feed(line.rstrip("\r"))
                if message is not None:
                    feed(message.id, message.event)
                    if message.event.get("type") in _CLOSING:
                        closed = True
                elapsed = time.monotonic() - t0
                if not cancel_sent and elapsed > self._timeout_s:
                    self._log(f"  over {self._timeout_s:.0f}s — cancelling the run")
                    self.cancel(run_id, token)
                    cancel_sent = True
                    record.client_error = "timeout"
                elif cancel_sent and elapsed > self._timeout_s + _CANCEL_GRACE_S:
                    break
            last = parser.close()
            if last is not None:
                feed(last.id, last.event)
                closed = closed or last.event.get("type") in _CLOSING
        except httpx.TransportError as exc:
            if record.client_error is None:
                record.client_error = f"stream_error: {type(exc).__name__}"
            return closed
        if not closed and record.client_error is None:
            record.client_error = "stream_error: ended without a closing event"
        return closed

    def _rejoin(
        self,
        feed: Callable[[str | None, dict[str, Any]], None],
        record: SegmentRecord,
        run_id: str,
        token: str,
        t0: float,
        cursor: str | None,
    ) -> bool:
        self._log(f"  stream broke — rejoining after {cursor or '0'}")
        try:
            with self._http.stream(
                "GET",
                f"{self.base_url}/v1/runs/{run_id}/events",
                params={"after": cursor or "0"},
                headers={"Accept": "text/event-stream", RUN_TOKEN_HEADER: token},
            ) as resp:
                if resp.status_code != 200:
                    resp.read()
                    record.client_error = f"stream_error: rejoin {resp.status_code}"
                    return False
                return self._read(resp, feed, record, run_id, token, t0)
        except httpx.TransportError as exc:
            record.client_error = f"stream_error: {type(exc).__name__}"
            return False

    def cancel(self, run_id: str, token: str | None) -> None:
        if token is None:
            return
        with contextlib.suppress(httpx.HTTPError):
            self._http.post(
                f"{self.base_url}/v1/runs/{run_id}/cancel",
                headers={RUN_TOKEN_HEADER: token},
                timeout=10.0,
            )


def _body(
    thread_id: str,
    history: list[dict[str, Any]],
    forwarded: dict[str, Any],
    *,
    resume: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "threadId": thread_id,
        "runId": str(uuid.uuid4()),
        "messages": [dict(m) for m in history],
        "tools": [],
        "context": [],
        "state": {},
        "forwardedProps": forwarded,
    }
    if resume:
        body["resume"] = resume
    return body


def _retry_after(resp: httpx.Response) -> float:
    try:
        return max(1.0, min(120.0, float(resp.headers.get("Retry-After", "10"))))
    except ValueError:
        return 10.0


def _error_of(resp: httpx.Response) -> tuple[str, str]:
    try:
        body = resp.json()
    except (json.JSONDecodeError, ValueError):
        return f"http_{resp.status_code}", resp.text[:300]
    if isinstance(body, dict):
        return str(body.get("code") or f"http_{resp.status_code}"), str(body.get("message") or "")
    return f"http_{resp.status_code}", ""
