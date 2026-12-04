"""A fake Claude Code CLI session for the `claude-sdk` adapter's tests.

It plays scripted model turns the way the real CLI does (measured in the
wave 6 spike, `docs/PLAN-harness-trials.md` H18/H23): each turn streams
`StreamEvent`s and one `AssistantMessage` per content block; the turn's
tool calls go through the session's `PreToolUse` hook, the allowed ones
run our handlers concurrently and come back as a `UserMessage`, and if
any was deferred the session ends with `terminal_reason="tool_deferred"`
after the batch's other calls finish. It writes a transcript in the CLI's
entry shapes into the session store (mirrored at the end of the session).

On a resume (`spec.resume`) it does what the CLI does with the stored
transcript: every deferred call without a result except the **last** is
lost (recorded in `lost`), and the last one is re-run through the hook
and our handler before the script continues.

The messages are the real SDK types, so the adapter's `isinstance`
checks are exercised as in production. No subprocess, no network.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    MirrorErrorMessage,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from agent_py.runs.claude_sdk_harness import SessionSpec
from agent_py.runs.claude_sdk_transcript import deferred_calls

CLI = "mcp__hb__"


@dataclass
class Turn:
    """One model call."""

    text: str = ""
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    """(tool_use id, our tool name, args)."""
    thinking: str = ""
    hang: bool = False
    """Stream `text`, then wait until the session is interrupted."""
    gap: float = 0.0
    """Wait this long before each text delta, noting `sent <delta>` in
    `Played.timeline` as it goes out."""


@dataclass
class Script:
    turns: list[Turn] = field(default_factory=list)
    result: dict[str, Any] | None = None
    """Overrides for the final `ResultMessage` (subtype, is_error, …)."""
    mirror_error: bool = False
    connect_error: Exception | None = None
    float_args: bool = False
    """Hand handlers ints as floats (the hook saw ints): ids then can't be
    matched on the args byte for byte."""


@dataclass
class Played:
    """What one session saw."""

    spec: SessionSpec
    prompt: list[dict[str, Any]] | None = None
    hook_decisions: list[tuple[str, str]] = field(default_factory=list)
    tool_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    lost: list[str] = field(default_factory=list)
    rerun: str | None = None
    timeline: list[str] = field(default_factory=list)
    interrupted: bool = False
    disconnected: bool = False
    resumed_entries: list[dict[str, Any]] | None = None


class FakeCli:
    """`SessionFactory`: one `Script` per session, in order."""

    def __init__(self, *scripts: Script) -> None:
        self.scripts = list(scripts)
        self.sessions: list[Played] = []

    def __call__(self, spec: SessionSpec) -> _Session:
        if not self.scripts:
            raise AssertionError("unexpected session")
        played = Played(spec)
        self.sessions.append(played)
        return _Session(self.scripts.pop(0), played)


class _Session:
    def __init__(self, script: Script, played: Played) -> None:
        self.script = script
        self.played = played
        self.spec = played.spec
        self.sid = self.spec.resume or str(uuid.uuid4())
        self.entries: list[dict[str, Any]] = []
        self.parent: str | None = None
        self._interrupt = asyncio.Event()
        self._prompted = asyncio.Event()

    # --- the SdkSession protocol ---

    async def connect(self, prompt: Any = None) -> None:
        if self.script.connect_error is not None:
            raise self.script.connect_error

    async def query(self, prompt: str | AsyncIterable[dict[str, Any]]) -> None:
        assert not isinstance(prompt, str)
        async for msg in prompt:
            self.played.prompt = msg["message"]["content"]
        self._prompted.set()

    async def interrupt(self) -> None:
        self.played.interrupted = True
        self._interrupt.set()

    async def disconnect(self) -> None:
        self.played.disconnected = True

    def receive_response(self) -> AsyncIterator[Any]:
        return self._play()

    # --- the transcript ---

    def _entry(self, kind: str, **fields: Any) -> dict[str, Any]:
        e = {
            "type": kind,
            "uuid": str(uuid.uuid4()),
            "parentUuid": self.parent,
            "isSidechain": False,
            "userType": "external",
            "entrypoint": "sdk-py",
            "cwd": str(self.spec.cwd),
            "sessionId": self.sid,
            "version": "2.1.332",
            "timestamp": "2026-12-02T00:00:00.000Z",
            **fields,
        }
        self.parent = e["uuid"]
        self.entries.append(e)
        return e

    def _tools(self) -> dict[str, Any]:
        return {t.cli_name: t.handler for t in self.spec.tools}

    async def _hook(self, cid: str, name: str, args: dict[str, Any]) -> str:
        out = await self.spec.pre_tool_use({"tool_name": CLI + name, "tool_input": args}, cid)
        decision = str(out["hookSpecificOutput"]["permissionDecision"])
        self.played.hook_decisions.append((cid, decision))
        return decision

    async def _run(self, cid: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if self.script.float_args:
            args = {k: float(v) if isinstance(v, int) else v for k, v in args.items()}
        result = await self._tools()[CLI + name](dict(args))
        self.played.tool_results[cid] = result
        return result

    # --- the play ---

    async def _play(self) -> AsyncIterator[Any]:
        yield SystemMessage(
            subtype="init",
            data={"tools": [t.cli_name for t in self.spec.tools], "session_id": self.sid},
        )
        if self.spec.resume:
            stored = self.spec.store.data.get(self.sid, [])
            self.played.resumed_entries = [dict(e) for e in stored]
            self.entries = [dict(e) for e in stored]
            self.parent = stored[-1].get("uuid") if stored else None
            pending = deferred_calls(stored)
            if pending:
                last = pending[-1]
                self.played.lost = [p.tool_use_id for p in pending[:-1]]
                name = last.tool_name[len(CLI) :]
                decision = await self._hook(last.tool_use_id, name, last.tool_input)
                assert decision == "allow", decision
                res = await self._run(last.tool_use_id, name, last.tool_input)
                self.played.rerun = last.tool_use_id
                self._entry(
                    "user",
                    message={
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": last.tool_use_id, **res}
                        ],
                    },
                )
                yield UserMessage(
                    content=[
                        ToolResultBlock(
                            last.tool_use_id, res["content"], res.get("is_error") or None
                        )
                    ]
                )
        if self.played.prompt is None and not self.spec.resume:
            await asyncio.wait_for(self._prompted.wait(), 5)
        if self.played.prompt is not None:
            self._entry("user", message={"role": "user", "content": self.played.prompt})

        stop: dict[str, Any] = {"terminal_reason": "completed"}
        for turn in self.script.turns:
            if self._interrupt.is_set():
                break
            msg_id = f"msg_{uuid.uuid4().hex[:8]}"
            yield self._stream({"type": "message_start", "message": {"id": msg_id}})
            if turn.thinking:
                yield self._delta({"type": "thinking_delta", "thinking": turn.thinking})
            if turn.text:
                for word in turn.text.split(" "):
                    if turn.gap:
                        await asyncio.sleep(turn.gap)
                        self.played.timeline.append(f"sent {word} ")
                    yield self._delta({"type": "text_delta", "text": word + " "})
                if turn.hang:
                    await self._interrupt.wait()
                    stop = {
                        "subtype": "error_during_execution",
                        "terminal_reason": "aborted_streaming",
                    }
                    break
                self._entry(
                    "assistant",
                    message={
                        "id": msg_id,
                        "role": "assistant",
                        "content": [{"type": "text", "text": turn.text}],
                    },
                )
                yield AssistantMessage(content=[TextBlock(turn.text)], model=self.spec.model)
            yield self._stream({"type": "message_stop"})
            if not turn.calls:
                continue
            uses: dict[str, dict[str, Any]] = {}
            for cid, name, args in turn.calls:
                uses[cid] = self._entry(
                    "assistant",
                    message={
                        "id": msg_id,
                        "role": "assistant",
                        "content": [
                            {"type": "tool_use", "id": cid, "name": CLI + name, "input": args}
                        ],
                    },
                )
                yield AssistantMessage(
                    content=[ToolUseBlock(cid, CLI + name, args)], model=self.spec.model
                )
            decisions = [await self._hook(cid, name, args) for cid, name, args in turn.calls]
            deferred = [c for c, d in zip(turn.calls, decisions, strict=True) if d == "defer"]
            for cid, name, args in deferred:
                self._entry(
                    "attachment",
                    attachment={
                        "type": "hook_deferred_tool",
                        "toolUseID": cid,
                        "toolName": CLI + name,
                        "toolInput": args,
                        "hookName": "settings",
                        "hookEvent": "PreToolUse",
                    },
                )
            allowed = [c for c, d in zip(turn.calls, decisions, strict=True) if d == "allow"]
            results = await asyncio.gather(*(self._run(cid, n, a) for cid, n, a in allowed))
            blocks = []
            for (cid, _n, _a), res in zip(allowed, results, strict=True):
                self.parent = uses[cid]["uuid"]
                self._entry(
                    "user",
                    message={
                        "role": "user",
                        "content": [{"type": "tool_result", "tool_use_id": cid, **res}],
                    },
                    sourceToolAssistantUUID=uses[cid]["uuid"],
                )
                blocks.append(ToolResultBlock(cid, res["content"], res.get("is_error") or None))
            denied = [c for c, d in zip(turn.calls, decisions, strict=True) if d == "deny"]
            for cid, _n, _a in denied:
                blocks.append(ToolResultBlock(cid, "Permission denied", True))
            if blocks:
                yield UserMessage(content=blocks)
            if deferred:
                stop = {"terminal_reason": "tool_deferred"}
                break

        await self.spec.store.append({"project_key": "x", "session_id": self.sid}, self.entries)
        if self.script.mirror_error:
            yield MirrorErrorMessage(subtype="mirror_error", data={}, error="store down")
        fields: dict[str, Any] = {
            "subtype": "success",
            "duration_ms": 1,
            "duration_api_ms": 1,
            "is_error": False,
            "num_turns": len(self.script.turns),
            "session_id": self.sid,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            **stop,
            **(self.script.result or {}),
        }
        yield ResultMessage(**fields)

    def _stream(self, event: dict[str, Any]) -> StreamEvent:
        return StreamEvent(uuid=str(uuid.uuid4()), session_id=self.sid, event=event)

    def _delta(self, delta: dict[str, Any]) -> StreamEvent:
        return self._stream({"type": "content_block_delta", "index": 0, "delta": delta})
