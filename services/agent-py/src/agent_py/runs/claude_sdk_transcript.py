"""The Claude Code CLI's session transcript, as the `claude-sdk` agent
reads and edits it (harness trials wave 6, H18/H23).

A session's state is the CLI's own transcript: one JSON entry per line of
its `<session>.jsonl`, mirrored to us through the SDK's `SessionStore`
(`append` / `load`). The format is the CLI's and undocumented — which is
why the SDK is pinned exactly (`claude-agent-sdk==0.2.189`, CLI 2.1.332)
and `tests/test_claude_sdk_transcript.py` replays a transcript recorded
from a real session against this module (the golden edit-and-resume
test). Everything here is pure: no SDK import.

What the adapter needs from it:

* **The pending set.** A `PreToolUse` hook answering `defer` stops the
  session after the batch's other calls finish; the CLI writes one
  `attachment` entry `{type: "hook_deferred_tool", toolUseID, toolName,
  toolInput}` per deferred call. `ResultMessage.deferred_tool_use` names
  only the last, so the full set is read here (`deferred_calls`).
* **The edit (H23).** On a resume, the CLI re-runs only the *last*
  deferred call; an earlier one disappears unless it has a result. So
  every pending call but the last gets our answer written in as the
  CLI's own `tool_result` entry, in place of its `hook_deferred_tool`
  entry (`answer_deferred`) — then the session resumes with no prompt
  and the CLI re-runs the last one, whose answer our tool returns.
* **The check.** `resumable` says whether the transcript still looks the
  way the edit expects (every pending call deferred, with its `tool_use`
  entry and no result yet). When it doesn't, the adapter falls back to
  giving the model the answers as a user message.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

__all__ = [
    "DeferredCall",
    "TranscriptAnswer",
    "answer_deferred",
    "deferred_calls",
    "resumable",
]

_DEFERRED = "hook_deferred_tool"


@dataclass(frozen=True)
class DeferredCall:
    tool_use_id: str
    tool_name: str
    """The CLI's name (`mcp__<server>__<tool>`)."""
    tool_input: dict[str, Any]


@dataclass(frozen=True)
class TranscriptAnswer:
    """The tool result written for one pending call."""

    text: str
    is_error: bool = False


def _deferral(entry: Mapping[str, Any]) -> Mapping[str, Any] | None:
    if entry.get("type") != "attachment":
        return None
    att = entry.get("attachment")
    if isinstance(att, Mapping) and att.get("type") == _DEFERRED:
        return att
    return None


def _content(entry: Mapping[str, Any]) -> list[Any]:
    message = entry.get("message")
    content = message.get("content") if isinstance(message, Mapping) else None
    return content if isinstance(content, list) else []


def _tool_use_entries(entries: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """`tool_use` id → the assistant entry holding it."""
    out: dict[str, Mapping[str, Any]] = {}
    for e in entries:
        if e.get("type") != "assistant":
            continue
        for block in _content(e):
            if isinstance(block, Mapping) and block.get("type") == "tool_use":
                bid = block.get("id")
                if isinstance(bid, str):
                    out[bid] = e
    return out


def _answered(entries: Sequence[Mapping[str, Any]]) -> set[str]:
    """Ids of the `tool_use`s that have a `tool_result`."""
    out: set[str] = set()
    for e in entries:
        if e.get("type") != "user":
            continue
        for block in _content(e):
            if isinstance(block, Mapping) and block.get("type") == "tool_result":
                tid = block.get("tool_use_id")
                if isinstance(tid, str):
                    out.add(tid)
    return out


def deferred_calls(entries: Sequence[Mapping[str, Any]]) -> list[DeferredCall]:
    """The calls the session stopped on, in the order the CLI deferred
    them: every `hook_deferred_tool` entry whose call has no result yet."""
    answered = _answered(entries)
    out: list[DeferredCall] = []
    seen: set[str] = set()
    for e in entries:
        att = _deferral(e)
        if att is None:
            continue
        tid, name, args = att.get("toolUseID"), att.get("toolName"), att.get("toolInput")
        if not isinstance(tid, str) or not isinstance(name, str) or tid in answered:
            continue
        if tid in seen:
            continue
        seen.add(tid)
        out.append(DeferredCall(tid, name, dict(args) if isinstance(args, Mapping) else {}))
    return out


def resumable(entries: Sequence[Mapping[str, Any]], pending_ids: Sequence[str]) -> bool:
    """Whether the transcript is as the edit expects: exactly `pending_ids`
    are deferred, in that order, each with its `tool_use` entry."""
    if not pending_ids:
        return False
    deferred = [d.tool_use_id for d in deferred_calls(entries)]
    if deferred != list(pending_ids):
        return False
    uses = _tool_use_entries(entries)
    return all(tid in uses and isinstance(uses[tid].get("uuid"), str) for tid in pending_ids)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def answer_deferred(
    entries: Sequence[Mapping[str, Any]], answers: Mapping[str, TranscriptAnswer]
) -> list[dict[str, Any]]:
    """A copy of `entries` with each deferred call in `answers` answered:
    its `hook_deferred_tool` entry replaced by a `tool_result` entry in the
    CLI's own shape (parented on the call's `tool_use` entry), so the CLI no
    longer treats it as deferred. Raises `ValueError` if a call isn't a
    deferred one with its `tool_use` entry (call `resumable` first)."""
    uses = _tool_use_entries(entries)
    out: list[dict[str, Any]] = [dict(e) for e in entries]
    done: set[str] = set()
    for i, e in enumerate(out):
        att = _deferral(e)
        if att is None:
            continue
        tid = att.get("toolUseID")
        if not isinstance(tid, str) or tid not in answers or tid in done:
            continue
        use = uses.get(tid)
        if use is None:
            raise ValueError(f"no tool_use entry for deferred call {tid}")
        answer = answers[tid]
        parts = [{"type": "text", "text": answer.text}]
        block: dict[str, Any] = {"tool_use_id": tid, "type": "tool_result", "content": parts}
        if answer.is_error:
            block["is_error"] = True
        out[i] = {
            "parentUuid": use.get("uuid"),
            "isSidechain": use.get("isSidechain", False),
            "type": "user",
            "message": {"role": "user", "content": [block]},
            "uuid": str(uuid.uuid4()),
            "timestamp": _now(),
            "toolUseResult": parts,
            "sourceToolAssistantUUID": use.get("uuid"),
            "userType": use.get("userType", "external"),
            "entrypoint": use.get("entrypoint", "sdk-py"),
            "cwd": use.get("cwd"),
            "sessionId": use.get("sessionId"),
            "version": use.get("version"),
        }
        done.add(tid)
    missing = set(answers) - done
    if missing:
        raise ValueError(f"not deferred in the transcript: {sorted(missing)}")
    return out
