"""The agent ids a run may name (harness trials, H2/H12/H13).

An **agent** is what runs a run — a harness (`runs/harness.py`). A run
picks one with `forwardedProps.agent` (absent = `standard`); the
frontend never learns what runs behind an id (Q8). This module only
names the ids — no imports, so the catalog (`model_allowlist.py`) and
the settings can validate against it; `runs/agents.py` maps them onto
harnesses.
"""

from __future__ import annotations

STANDARD_AGENT = "standard"
"""The native harness (`runs/native_harness.py`) — every run's default."""

DEEP_AGENT = "deep"
"""LangChain deepagents (`runs/deep_harness.py`, harness trials wave 4);
served when `RUNS_AGENTS` lists it and the `deep` extra is installed."""

CLAUDE_SDK_AGENT = "claude-sdk"
"""The Claude Agent SDK (`runs/claude_sdk_harness.py`, harness trials
wave 6); served when `RUNS_AGENTS` lists it. Needs the `claude-sdk` extra
(opt-in in the image): listed without it, the service stops at boot."""

CATALOG_AGENTS: frozenset[str] = frozenset({STANDARD_AGENT, DEEP_AGENT, CLAUDE_SDK_AGENT})
"""What a `config/models.json` model's `agents` may list."""

STUB_ALT_AGENT = "stub-alt"
"""A test-only agent: a second stub harness, registered only under
`RUNS_STUB_HARNESS=true` (the e2e smoke and the conformance suite), so a
second agent can be exercised while only `standard` exists. Never in the
catalog; offered for every model when served."""

TEST_AGENTS: tuple[str, ...] = (STUB_ALT_AGENT,)

KNOWN_AGENTS: frozenset[str] = CATALOG_AGENTS | frozenset(TEST_AGENTS)
"""Every id `RUNS_AGENTS` may list."""

__all__ = [
    "CATALOG_AGENTS",
    "CLAUDE_SDK_AGENT",
    "DEEP_AGENT",
    "KNOWN_AGENTS",
    "STANDARD_AGENT",
    "STUB_ALT_AGENT",
    "TEST_AGENTS",
]
