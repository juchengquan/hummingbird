"""The agent registry: which harness runs a run (harness trials, H2/H3/H12/H13).

A run names its **agent** in `forwardedProps.agent` (absent =
`standard`). Each agent id maps to a harness factory here; the frontend
never learns what runs behind an id (Q8). Three sets decide what a run
may name:

* **known** — the catalog ids (`standard`, and `deep` / `claude-sdk`,
  reserved for later waves), plus the test agent `stub-alt` under
  `RUNS_STUB_HARNESS=true`. Anything else is `400 unknown_agent`.
* **served** — enabled by `RUNS_AGENTS` AND implemented (a factory is
  registered). `standard` always is. `deep` / `claude-sdk` have no
  factory yet, so they are never served.
* **offered for a model** — `standard`, the model's catalog `agents`
  (`config/models.json`) that are served, and a served test agent
  (offered for every model). Under `auto`, what both models of the
  routing pair offer. `GET /v1/models` lists exactly this; a known agent
  outside it is `400 agent_unavailable`.

Any agent but `standard` runs interactive runs only (H3): on a
background run it is `400 agent_interactive_only`. Background runs are
executed by the task worker, which only runs the native loop.

To add an agent: implement its `HarnessAdapter`, register a factory in
`_FACTORIES`, and (for a catalog agent) list it on the models that may
run it. Nothing else changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..agent_ids import CATALOG_AGENTS, STANDARD_AGENT, STUB_ALT_AGENT, TEST_AGENTS
from ..model_allowlist import AUTO_MODEL_ID, ModelAllowlist
from ..settings import Settings
from .harness import HarnessAdapter
from .model import RunMode
from .native_harness import build_native_harness
from .stub_harness import StubHarness

__all__ = [
    "AgentHarnesses",
    "AgentRefused",
    "agents_for_model",
    "build_agent_harnesses",
    "check_agent",
    "implemented_agents",
    "known_agents",
    "served_agents",
]

HarnessFactory = Callable[[Settings], HarnessAdapter]


def _standard(settings: Settings) -> HarnessAdapter:
    """The native harness, or the model-free stub under `RUNS_STUB_HARNESS`."""
    return StubHarness() if settings.RUNS_STUB_HARNESS else build_native_harness(settings)


def _stub_alt(_settings: Settings) -> HarnessAdapter:
    return StubHarness(name=STUB_ALT_AGENT, reply="Stub-alt reply to", resumed="Stub-alt resumed")


_FACTORIES: Mapping[str, HarnessFactory] = {
    STANDARD_AGENT: _standard,
    STUB_ALT_AGENT: _stub_alt,
}
"""Agent id → harness factory. `deep` / `claude-sdk` get theirs in later waves."""


def known_agents(settings: Settings) -> frozenset[str]:
    """The ids a run may name at all; the test agent only under the stub."""
    if settings.RUNS_STUB_HARNESS:
        return CATALOG_AGENTS | frozenset(TEST_AGENTS)
    return CATALOG_AGENTS


def implemented_agents(settings: Settings) -> frozenset[str]:
    """The known ids with a registered harness factory."""
    return frozenset(a for a in _FACTORIES if a in known_agents(settings))


def served_agents(settings: Settings) -> tuple[str, ...]:
    """Enabled (`RUNS_AGENTS`) AND implemented, `standard` first."""
    implemented = implemented_agents(settings)
    return tuple(a for a in settings.runs_agents if a in implemented)


def agents_for_model(
    model_id: str, *, allowlist: ModelAllowlist, served: Sequence[str]
) -> list[str]:
    """The agents a run on `model_id` may name here: `standard`, then the
    model's served catalog agents (catalog order), then the served test
    agents. `auto`: those both models of the routing pair offer."""
    if model_id == AUTO_MODEL_ID:
        pair = allowlist.routing
        if pair is None:
            return [STANDARD_AGENT]
        weak = agents_for_model(pair.weak, allowlist=allowlist, served=served)
        strong = agents_for_model(pair.strong, allowlist=allowlist, served=served)
        return [a for a in strong if a in weak]
    out = [STANDARD_AGENT]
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
    default model; it is already known to be a catalog id (or `auto`)."""
    agent = requested or STANDARD_AGENT
    if agent == STANDARD_AGENT:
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
    def standard(self) -> HarnessAdapter:
        return self.by_agent[STANDARD_AGENT]

    def for_agent(self, agent: str) -> HarnessAdapter:
        """The harness of a served agent (`check_agent` returned it)."""
        return self.by_agent[agent]


def build_agent_harnesses(
    settings: Settings, *, standard: HarnessAdapter | None = None
) -> AgentHarnesses:
    """A harness for every served agent. `standard` overrides the standard
    agent's (tests inject a native harness over a fake model client)."""
    by_agent: dict[str, HarnessAdapter] = {}
    for agent in served_agents(settings):
        if agent == STANDARD_AGENT and standard is not None:
            by_agent[agent] = standard
        else:
            by_agent[agent] = _FACTORIES[agent](settings)
    return AgentHarnesses(by_agent=by_agent)
