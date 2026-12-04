"""The task file: what each evaluation task sends and how it answers.

A TOML file (`tasks.toml` beside this module is the fixed set, H5) with
one `[[task]]` table per task:

```toml
[[task]]
id = "fetch-approval"            # unique, [a-z0-9-]
title = "Approval-gated webFetch"
kind = "approval"                # free text, groups tasks in the summary
turns = ["Fetch … and summarise …"]   # one user message per turn (or `prompt = "…"`)
good_answer = "…"                # for the owner — never graded automatically
skills = ["webFetch"]            # forwardedProps.skills ids
require_approval_for = ["webFetch"]
max_steps = 8                    # forwardedProps.maxSteps (absent: the chat default)
reasoning_effort = "low"         # optional
system_prompt = "…"              # optional
needs = ["webSearch"]            # tools the deploy must offer, else the task is skipped
optional = false                 # true: runs only with --include-optional
est_input_tokens = 6000          # rough guess per case, for --dry-run only
est_output_tokens = 800
forwarded_props = { }            # any other forwardedProps, verbatim
max_resumes = 4                  # per turn

[task.answers]                   # how the script answers a pause
approval = "approve"             # approve | deny
input = "…"                      # an askUser free-form answer (absent: declined)
choice = ["python"]              # askUser options: those whose id/label contains a word, else the first
ui = "cancel"                    # renderUI parts: declined
```

Unknown keys are errors, so a typo never silently changes a task.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_TASKS",
    "Answers",
    "Task",
    "TaskFileError",
    "answer_interrupts",
    "load_tasks",
]

DEFAULT_TASKS = Path(__file__).with_name("tasks.toml")

NATIVE_AGENT = "native"
"""agent-py's native harness — what a run naming no agent runs on."""

_AGENT_ALIASES = {"standard": NATIVE_AGENT}
"""The native agent's id before harness trials H38, still accepted (an
older target lists it; `--agents standard` means `native`)."""


def canonical_agent(agent: str) -> str:
    """`agent` with a former id replaced by the current one."""
    return _AGENT_ALIASES.get(agent, agent)


_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_TASK_KEYS = frozenset(
    {
        "id",
        "title",
        "kind",
        "turns",
        "prompt",
        "good_answer",
        "skills",
        "require_approval_for",
        "max_steps",
        "reasoning_effort",
        "system_prompt",
        "needs",
        "optional",
        "est_input_tokens",
        "est_output_tokens",
        "forwarded_props",
        "max_resumes",
        "answers",
    }
)
_ANSWER_KEYS = frozenset({"approval", "input", "choice", "ui"})


class TaskFileError(ValueError):
    pass


@dataclass(frozen=True)
class Answers:
    """How the script answers a paused run (RUN_EVENTS.md § 4)."""

    approval: bool = True
    input: str | None = None
    choice: tuple[str, ...] = ()


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    kind: str
    turns: tuple[str, ...]
    good_answer: str
    skills: tuple[str, ...] = ()
    require_approval_for: tuple[str, ...] = ()
    max_steps: int | None = None
    reasoning_effort: str | None = None
    system_prompt: str | None = None
    needs: tuple[str, ...] = ()
    optional: bool = False
    est_input_tokens: int = 3000
    est_output_tokens: int = 500
    forwarded_props: Mapping[str, Any] = field(default_factory=dict)
    max_resumes: int = 4
    answers: Answers = field(default_factory=Answers)

    def forwarded(self, *, model: str, agent: str) -> dict[str, Any]:
        """The run's `forwardedProps`, as the browser composes them: the
        agent only when it isn't `native` (absent means it)."""
        fp: dict[str, Any] = {"model": model}
        if canonical_agent(agent) != NATIVE_AGENT:
            fp["agent"] = agent
        if self.skills:
            fp["skills"] = [{"id": s} for s in self.skills]
        if self.require_approval_for:
            fp["requireApprovalFor"] = list(self.require_approval_for)
        if self.max_steps is not None:
            fp["maxSteps"] = self.max_steps
        if self.reasoning_effort is not None:
            fp["reasoningEffort"] = self.reasoning_effort
        if self.system_prompt is not None:
            fp["systemPrompt"] = self.system_prompt
        fp.update(self.forwarded_props)
        return fp


def load_tasks(path: Path = DEFAULT_TASKS) -> list[Task]:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise TaskFileError(f"{path}: {exc}") from exc
    extra = set(raw) - {"task"}
    if extra:
        raise TaskFileError(f"{path}: unknown top-level keys {sorted(extra)}")
    entries = raw.get("task")
    if not isinstance(entries, list) or not entries:
        raise TaskFileError(f"{path}: no [[task]] tables")
    tasks = [_task(e, path) for e in entries]
    seen: set[str] = set()
    for t in tasks:
        if t.id in seen:
            raise TaskFileError(f"{path}: duplicate task id {t.id!r}")
        seen.add(t.id)
    return tasks


def _task(entry: object, path: Path) -> Task:
    if not isinstance(entry, dict):
        raise TaskFileError(f"{path}: a [[task]] entry is not a table")
    where = f"{path}: task {entry.get('id', '?')!r}"
    unknown = set(entry) - _TASK_KEYS
    if unknown:
        raise TaskFileError(f"{where}: unknown keys {sorted(unknown)}")
    task_id = entry.get("id")
    if not isinstance(task_id, str) or not _ID.match(task_id):
        raise TaskFileError(f"{where}: `id` must match {_ID.pattern}")
    if "turns" in entry and "prompt" in entry:
        raise TaskFileError(f"{where}: give `turns` or `prompt`, not both")
    turns_raw = entry.get("turns", [entry["prompt"]] if "prompt" in entry else None)
    turns = _strings(turns_raw, f"{where}: `turns`")
    if not turns or any(not t.strip() for t in turns):
        raise TaskFileError(f"{where}: needs at least one non-empty turn")
    answers_raw = entry.get("answers", {})
    if not isinstance(answers_raw, dict) or set(answers_raw) - _ANSWER_KEYS:
        raise TaskFileError(f"{where}: `answers` keys are {sorted(_ANSWER_KEYS)}")
    approval = answers_raw.get("approval", "approve")
    if approval not in ("approve", "deny"):
        raise TaskFileError(f"{where}: `answers.approval` is approve or deny")
    if answers_raw.get("ui", "cancel") != "cancel":
        raise TaskFileError(f"{where}: `answers.ui` can only be cancel")
    fp = entry.get("forwarded_props", {})
    if not isinstance(fp, dict):
        raise TaskFileError(f"{where}: `forwarded_props` must be a table")
    max_steps = entry.get("max_steps")
    if max_steps is not None and (not isinstance(max_steps, int) or not 1 <= max_steps <= 50):
        raise TaskFileError(f"{where}: `max_steps` is 1..50")
    effort = entry.get("reasoning_effort")
    if effort is not None and effort not in ("low", "medium", "high"):
        raise TaskFileError(f"{where}: `reasoning_effort` is low, medium or high")
    max_resumes = entry.get("max_resumes", 4)
    if not isinstance(max_resumes, int) or not 0 <= max_resumes <= 20:
        raise TaskFileError(f"{where}: `max_resumes` is 0..20")
    return Task(
        id=task_id,
        title=_text(entry, "title", where),
        kind=_text(entry, "kind", where),
        turns=tuple(turns),
        good_answer=_text(entry, "good_answer", where).strip(),
        skills=tuple(_strings(entry.get("skills", []), f"{where}: `skills`")),
        require_approval_for=tuple(
            _strings(entry.get("require_approval_for", []), f"{where}: `require_approval_for`")
        ),
        max_steps=max_steps,
        reasoning_effort=effort,
        system_prompt=_opt_text(entry, "system_prompt", where),
        needs=tuple(_strings(entry.get("needs", []), f"{where}: `needs`")),
        optional=_bool(entry, "optional", where),
        est_input_tokens=_count(entry, "est_input_tokens", 3000, where),
        est_output_tokens=_count(entry, "est_output_tokens", 500, where),
        forwarded_props=dict(fp),
        max_resumes=max_resumes,
        answers=Answers(
            approval=approval == "approve",
            input=_opt_text(answers_raw, "input", where),
            choice=tuple(_strings(answers_raw.get("choice", []), f"{where}: `answers.choice`")),
        ),
    )


def _strings(value: object, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TaskFileError(f"{where} must be a list of strings")
    return [str(v) for v in value]


def _text(entry: Mapping[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TaskFileError(f"{where}: `{key}` is required text")
    return value


def _opt_text(entry: Mapping[str, Any], key: str, where: str) -> str | None:
    value = entry.get(key)
    if value is not None and not isinstance(value, str):
        raise TaskFileError(f"{where}: `{key}` must be text")
    return value


def _bool(entry: Mapping[str, Any], key: str, where: str) -> bool:
    value = entry.get(key, False)
    if not isinstance(value, bool):
        raise TaskFileError(f"{where}: `{key}` must be true or false")
    return value


def _count(entry: Mapping[str, Any], key: str, default: int, where: str) -> int:
    value = entry.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise TaskFileError(f"{where}: `{key}` must be a whole number")
    return value


# --- Answering a pause ---------------------------------------------------------------


def answer_interrupts(
    interrupts: Sequence[Mapping[str, Any]], answers: Answers
) -> list[dict[str, Any]]:
    """One AG-UI `ResumeEntry` per open interrupt (RUN_EVENTS.md § 4.2),
    from the task's answer policy: an approval approved or denied; an
    `askUser` free-form question answered with `answers.input`; a choice
    answered with the options matching `answers.choice` (the first option
    when none match); anything else — a `renderUI` part, a question
    without a canned answer — declined (`status: cancelled`)."""
    out: list[dict[str, Any]] = []
    for interrupt in interrupts:
        interrupt_id = str(interrupt.get("id"))
        reason = interrupt.get("reason", "approval")
        payload: dict[str, Any] | None = None
        if reason == "approval":
            payload = {"approved": answers.approval}
        elif reason == "input" and answers.input is not None:
            payload = {"value": answers.input}
        elif reason == "choice":
            selection = _select(interrupt, answers.choice)
            if selection:
                payload = {"selection": selection}
        if payload is None:
            out.append({"interruptId": interrupt_id, "status": "cancelled"})
        else:
            out.append({"interruptId": interrupt_id, "status": "resolved", "payload": payload})
    return out


def _select(interrupt: Mapping[str, Any], words: Sequence[str]) -> list[str]:
    meta = interrupt.get("metadata")
    hb = meta.get("hummingbird") if isinstance(meta, Mapping) else None
    options = hb.get("options") if isinstance(hb, Mapping) else None
    if not isinstance(options, list):
        return []
    ids: list[tuple[str, str]] = [
        (str(o["id"]), f"{o.get('id', '')} {o.get('label', '')}".lower())
        for o in options
        if isinstance(o, Mapping) and isinstance(o.get("id"), str)
    ]
    if not ids:
        return []
    multi = isinstance(hb, Mapping) and hb.get("multi") is True
    matched = [i for i, hay in ids if any(w.lower() in hay for w in words)]
    if not matched:
        return [ids[0][0]]
    return matched if multi else matched[:1]
