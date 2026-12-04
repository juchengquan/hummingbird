"""The agent registry: which harness runs a run (harness trials, H2/H3/H12/H13).

A run names its **agent** in `forwardedProps.agent` (absent =
`native`; `standard`, its id before H38, is an alias — `check_agent`).
Each agent id maps to a harness factory here; the frontend never learns
what runs behind an id (Q8). Three sets decide what a run may name:

* **known** — the catalog ids (`native`, `deep`, `claude-sdk`), plus
  the test agent `stub-alt` under `RUNS_STUB_HARNESS=true`. Anything
  else is `400 unknown_agent`.
* **served** — enabled by `RUNS_AGENTS` AND implemented (a factory is
  registered and what it imports is installed). `native` always is.
  `deep` (LangChain deepagents, `deep_harness.py`) needs the `deep` extra:
  without it a deploy still boots, with `deep` unserved and a warning.
  `claude-sdk` (the Claude Agent SDK, `claude_sdk_harness.py`, wave 6)
  needs the `claude-sdk` extra, which the default image leaves out
  (harness trials H11): listed without it, the service stops at boot
  with how to build the image with it.
* **offered for a model** — `native`, the model's catalog `agents`
  (`config/models.json`) that are served, and a served test agent
  (offered for every model). Under `auto`, what both models of the
  routing pair offer. `GET /v1/models` lists exactly this; a known agent
  outside it is `400 agent_unavailable`.

Any agent but `native` runs interactive runs only (H3): on a
background run it is `400 agent_interactive_only`. Background runs are
executed by the task worker, which only runs the native loop.

Under `RUNS_STUB_HARNESS=true` `native` is the model-free stub, while
`deep` stays the real deepagents adapter over a model-free in-process
transport (`deep_harness.stub_client_factory`): the conformance suite
and the e2e smoke exercise the real graph and event mapping for free.

The per-IP tool budgets (web tools, image generation) are one set per
process, shared by every agent's harness, so switching agents doesn't
reset them.

To add an agent: implement its `HarnessAdapter`, register a factory in
`_FACTORIES`, and (for a catalog agent) list it on the models that may
run it. Nothing else changes.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import structlog

from ..agent_ids import (
    CATALOG_AGENTS,
    CLAUDE_SDK_AGENT,
    DEEP_AGENT,
    NATIVE_AGENT,
    STUB_ALT_AGENT,
    TEST_AGENTS,
    canonical_agent,
)
from ..model_allowlist import AUTO_MODEL_ID, ModelAllowlist
from ..rate_limit import ToolBudgets
from ..settings import Settings
from .harness import HarnessAdapter
from .model import RunMode
from .native_harness import BudgetPolicy, build_native_harness
from .stub_harness import StubHarness

logger = structlog.get_logger(__name__)

__all__ = [
    "AgentHarnesses",
    "AgentRefused",
    "agents_for_model",
    "build_agent_harnesses",
    "check_agent",
    "deep_installed",
    "implemented_agents",
    "known_agents",
    "served_agents",
]

HarnessFactory = Callable[[Settings, BudgetPolicy], HarnessAdapter]
"""`(settings, the process's per-IP tool budgets) -> harness`."""


def _native(settings: Settings, budgets: BudgetPolicy) -> HarnessAdapter:
    """The native harness, or the model-free stub under `RUNS_STUB_HARNESS`."""
    if settings.RUNS_STUB_HARNESS:
        return StubHarness()
    return build_native_harness(settings, consume_budget=budgets)


def _stub_alt(_settings: Settings, _budgets: BudgetPolicy) -> HarnessAdapter:
    return StubHarness(name=STUB_ALT_AGENT, reply="Stub-alt reply to", resumed="Stub-alt resumed")


def _deep(settings: Settings, budgets: BudgetPolicy) -> HarnessAdapter:
    """LangChain deepagents — imported only here, when `deep` is served."""
    from .deep_harness import build_deep_harness

    return build_deep_harness(settings, consume_budget=budgets)


def _claude_sdk(settings: Settings, budgets: BudgetPolicy) -> HarnessAdapter:
    """The Claude Agent SDK, capped at `CLAUDE_SDK_MAX_SESSIONS` (H16).
    Imported only here, so the SDK (the `claude-sdk` extra) loads only
    when `RUNS_AGENTS` lists the agent."""
    from .claude_sdk_harness import build_claude_sdk_harness

    return build_claude_sdk_harness(settings, consume_budget=budgets)


_FACTORIES: Mapping[str, HarnessFactory] = {
    NATIVE_AGENT: _native,
    DEEP_AGENT: _deep,
    CLAUDE_SDK_AGENT: _claude_sdk,
    STUB_ALT_AGENT: _stub_alt,
}
"""Agent id → harness factory."""

_DEEP_MODULES = ("deepagents", "langchain", "langchain_anthropic", "langgraph")


def deep_installed() -> bool:
    """Whether the `deep` extra's packages can be imported (without
    importing them)."""
    try:
        return all(importlib.util.find_spec(m) is not None for m in _DEEP_MODULES)
    except (ImportError, ValueError):
        return False


_INSTALLED: Mapping[str, Callable[[], bool]] = {DEEP_AGENT: deep_installed}
"""Agents whose harness needs an optional extra and is left unserved
without it: id → whether it is there. (`claude-sdk` is not here: its
factory refuses to boot without the SDK instead.)"""


def known_agents(settings: Settings) -> frozenset[str]:
    """The ids a run may name at all; the test agent only under the stub."""
    if settings.RUNS_STUB_HARNESS:
        return CATALOG_AGENTS | frozenset(TEST_AGENTS)
    return CATALOG_AGENTS


def implemented_agents(settings: Settings) -> frozenset[str]:
    """The known ids with a registered harness factory whose packages are
    installed."""
    return frozenset(
        a
        for a in _FACTORIES
        if a in known_agents(settings) and (a not in _INSTALLED or _INSTALLED[a]())
    )


def served_agents(settings: Settings) -> tuple[str, ...]:
    """Enabled (`RUNS_AGENTS`) AND implemented, `native` first."""
    implemented = implemented_agents(settings)
    return tuple(a for a in settings.runs_agents if a in implemented)


def agents_for_model(
    model_id: str, *, allowlist: ModelAllowlist, served: Sequence[str]
) -> list[str]:
    """The agents a run on `model_id` may name here: `native`, then the
    model's served catalog agents (catalog order), then the served test
    agents. `auto`: those both models of the routing pair offer."""
    if model_id == AUTO_MODEL_ID:
        pair = allowlist.routing
        if pair is None:
            return [NATIVE_AGENT]
        weak = agents_for_model(pair.weak, allowlist=allowlist, served=served)
        strong = agents_for_model(pair.strong, allowlist=allowlist, served=served)
        return [a for a in strong if a in weak]
    out = [NATIVE_AGENT]
    out += [a for a in allowlist.catalog_agents(model_id) if a in served]
    out += [a for a in TEST_AGENTS if a in served]
    return out


class AgentRefused(ValueError):
    """A run's `forwardedProps.agent` this backend won't run: `400` with
    `code` `unknown_agent` / `agent_unavailable` / `agent_interactive_only`."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)

    def to_detail(self) -> dict[str, str]:
        return {"code": self.code, "message": str(self)}


def check_agent(
    requested: str | None,
    *,
    model: str | None,
    mode: RunMode,
    allowlist: ModelAllowlist,
    served: Sequence[str],
    known: frozenset[str],
) -> str:
    """The agent a run starts on, or `AgentRefused`. `model` absent → the
    default model; it is already known to be a catalog id (or `auto`).
    An alias (`standard`, H38) runs, and is recorded, as its agent."""
    agent = canonical_agent(requested) if requested else NATIVE_AGENT
    if agent == NATIVE_AGENT:
        return agent
    if agent not in known:
        raise AgentRefused("unknown_agent", f'Unknown agent "{agent}".')
    if mode == "background":
        raise AgentRefused(
            "agent_interactive_only",
            f'The "{agent}" agent runs chat turns only, not background tasks.',
        )
    model_id = model or allowlist.default_model
    if agent not in agents_for_model(model_id, allowlist=allowlist, served=served):
        raise AgentRefused(
            "agent_unavailable",
            f'The "{agent}" agent isn\'t available for this model on this server.',
        )
    return agent


@dataclass(frozen=True)
class AgentHarnesses:
    """One harness per served agent, built once with the run services."""

    by_agent: Mapping[str, HarnessAdapter]

    @property
    def native(self) -> HarnessAdapter:
        return self.by_agent[NATIVE_AGENT]

    def for_agent(self, agent: str) -> HarnessAdapter:
        """The harness of a served agent (`check_agent` returned it)."""
        return self.by_agent[agent]


def build_agent_harnesses(
    settings: Settings, *, native: HarnessAdapter | None = None
) -> AgentHarnesses:
    """A harness for every served agent. `native` overrides the native
    agent's (tests inject a native harness over a fake model client). An
    enabled agent whose extra is missing is left out, with a warning; a
    former id in `RUNS_AGENTS` (`standard`, H38) is served as its agent,
    with a warning."""
    served = served_agents(settings)
    for alias in settings.runs_agents_aliases:
        logger.warning(
            "runs.agent_alias",
            agent=alias,
            serves=canonical_agent(alias),
            hint=f"RUNS_AGENTS: `{alias}` is a former id; list `{canonical_agent(alias)}`",
        )
    for agent in settings.runs_agents:
        if agent in _INSTALLED and agent not in served and agent in known_agents(settings):
            logger.warning(
                "runs.agent_not_installed",
                agent=agent,
                hint=f"install the agent-py `{agent}` extra (uv sync --extra {agent})",
            )
    budgets = ToolBudgets.from_settings(settings)
    by_agent: dict[str, HarnessAdapter] = {}
    for agent in served:
        if agent == NATIVE_AGENT and native is not None:
            by_agent[agent] = native
        else:
            by_agent[agent] = _FACTORIES[agent](settings, budgets)
    return AgentHarnesses(by_agent=by_agent)
