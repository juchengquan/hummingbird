"""The agent ids a run may name (harness trials, H2/H12/H13).

An **agent** is what runs a run — a harness (`runs/harness.py`). A run
picks one with `forwardedProps.agent` (absent = `native`); the
frontend never learns what runs behind an id (Q8). This module only
names the ids — no imports, so the catalog (`model_allowlist.py`) and
the settings can validate against it; `runs/agents.py` maps them onto
harnesses.

The native agent's id was `standard` until harness trials wave 9 (H38).
`standard` stays an alias of `native` at every input — a run's
`forwardedProps.agent`, `RUNS_AGENTS`, the catalog's per-model `agents`
and a stored run's `metadata.agent` (rows are not rewritten): each goes
through `canonical_agent` before anything compares it.
"""

from __future__ import annotations

from collections.abc import Mapping

NATIVE_AGENT = "native"
"""The native harness (`runs/native_harness.py`) — every run's default."""

AGENT_ALIASES: Mapping[str, str] = {"standard": NATIVE_AGENT}
"""Former id → current id (H38): accepted wherever an agent id comes in."""

DEEP_AGENT = "deep"
"""LangChain deepagents (`runs/deep_harness.py`, harness trials wave 4);
served when `RUNS_AGENTS` lists it and the `deep` extra is installed."""

CLAUDE_SDK_AGENT = "claude-sdk"
"""The Claude Agent SDK (`runs/claude_sdk_harness.py`, harness trials
wave 6); served when `RUNS_AGENTS` lists it. Needs the `claude-sdk` extra
(opt-in in the image): listed without it, the service stops at boot."""

CATALOG_AGENTS: frozenset[str] = frozenset({NATIVE_AGENT, DEEP_AGENT, CLAUDE_SDK_AGENT})
"""What a `config/models.json` model's `agents` may list."""

STUB_ALT_AGENT = "stub-alt"
"""A test-only agent: a second stub harness, registered only under
`RUNS_STUB_HARNESS=true` (the e2e smoke and the conformance suite), so a
second agent can be exercised while only `native` exists. Never in the
catalog; offered for every model when served."""

TEST_AGENTS: tuple[str, ...] = (STUB_ALT_AGENT,)

KNOWN_AGENTS: frozenset[str] = CATALOG_AGENTS | frozenset(TEST_AGENTS)
"""Every id `RUNS_AGENTS` may list (an alias stands for its agent)."""


def canonical_agent(agent: str) -> str:
    """`agent` with a former id (`AGENT_ALIASES`) replaced by the current
    one; any other id, known or not, as is."""
    return AGENT_ALIASES.get(agent, agent)


__all__ = [
    "AGENT_ALIASES",
    "CATALOG_AGENTS",
    "CLAUDE_SDK_AGENT",
    "DEEP_AGENT",
    "KNOWN_AGENTS",
    "NATIVE_AGENT",
    "STUB_ALT_AGENT",
    "TEST_AGENTS",
    "canonical_agent",
]
