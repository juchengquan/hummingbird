"""Which agent (harness) runs a run — harness trials wave 3 (H2/H3/H12/H13).

* the catalog's per-model `agents` (validated at boot: only known ids);
* `RUNS_AGENTS` (the agents the deploy offers; unknown ids stop boot);
* served = enabled AND implemented (`deep` with its extra since wave 4 —
  without it unserved, with a warning; `claude-sdk` since wave 6 —
  without its extra the service stops at boot; `stub-alt` exists only
  under `RUNS_STUB_HARNESS`);
* `GET /v1/models` lists `agents` per model, `native` first;
* `POST /v1/runs` picks the harness by `forwardedProps.agent`, refusing
  `unknown_agent` / `agent_unavailable` / `agent_interactive_only`
  (400, nothing created) and records the agent on the run; a capped
  agent with no free session is `503 harness_busy` (H16), nothing created;
* H38 (wave 9): the native agent's id is `native`; `standard`, its id
  before, is an alias at every input — the request, `RUNS_AGENTS`, the
  catalog and a stored run's recorded agent on resume.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
import uuid
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
import structlog
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent_py.agent_ids import CATALOG_AGENTS, NATIVE_AGENT, STUB_ALT_AGENT
from agent_py.main import create_app
from agent_py.model_allowlist import (
    ModelConfigError,
    find_models_config,
    get_model_allowlist,
    parse_allowlist,
)
from agent_py.runs import agents, wiring
from agent_py.runs.agents import (
    AgentHarnesses,
    AgentRefused,
    agents_for_model,
    check_agent,
    served_agents,
)
from agent_py.runs.harness import CappedHarness
from agent_py.runs.wiring import RunServices, build_run_services
from agent_py.settings import Settings, get_settings

SECRET = "test-secret-do-not-use-in-prod-32-bytes!"
USER = "00000000-0000-4000-8000-000000000123"


def _auth() -> dict[str, str]:
    token = jwt.encode(
        {
            "sub": USER,
            "role": "authenticated",
            "aud": "authenticated",
            "exp": int(time.time()) + 600,
        },
        SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


# --- the catalog ----------------------------------------------------------------


def _catalog(**agents: Any) -> dict[str, Any]:
    return {
        "models": [
            {"id": "anthropic/a", "agents": agents.get("a", [])},
            {"id": "openai/b"},
        ]
    }


def test_catalog_agents_are_read_per_model() -> None:
    allowlist = parse_allowlist(_catalog(a=["deep", "claude-sdk"]), default_model="anthropic/a")
    assert allowlist.catalog_agents("anthropic/a") == ("deep", "claude-sdk")
    assert allowlist.catalog_agents("openai/b") == ()


@pytest.mark.parametrize(
    "agents",
    [["nope"], ["deep", "stub-alt"], "deep", [""], [1]],
)
def test_an_unknown_or_malformed_catalog_agent_refuses_boot(agents: object) -> None:
    """Only the catalog ids (`native`, `deep`, `claude-sdk`) — the test
    agent never comes from the catalog."""
    with pytest.raises(ModelConfigError, match="agents"):
        parse_allowlist(_catalog(a=agents), default_model="anthropic/a")


def test_a_catalog_may_name_the_native_agent_by_its_former_id() -> None:
    """H38: `standard` (or `native`) in a model's `agents` is the implied
    native agent — accepted and dropped, never a boot failure."""
    allowlist = parse_allowlist(
        _catalog(a=["standard", "deep", "native", "deep"]), default_model="anthropic/a"
    )
    assert allowlist.catalog_agents("anthropic/a") == ("deep",)


def test_repo_catalog_offers_the_trial_agents_per_h12() -> None:
    raw = json.loads(find_models_config().read_text())  # type: ignore[union-attr]
    trial = {m["id"] for m in raw["models"] if m.get("agents") == ["deep", "claude-sdk"]}
    assert trial == {
        "anthropic/claude-sonnet-4.6",
        "anthropic/claude-haiku-4.5",
        "deepseek/deepseek-v4-flash",
        "deepseek/deepseek-v4-pro",
        "minimax/minimax-m2.7",
        "minimax/minimax-m3.1-flash",
        "minimax/minimax-m3",
    }
    assert {a for m in raw["models"] for a in m.get("agents", [])} <= CATALOG_AGENTS


# --- RUNS_AGENTS -------------------------------------------------------------------


def test_runs_agents_defaults_to_native() -> None:
    assert Settings().runs_agents == (NATIVE_AGENT,)
    assert Settings(RUNS_AGENTS="").runs_agents == (NATIVE_AGENT,)


def test_runs_agents_is_a_comma_list_and_native_is_always_in_it() -> None:
    assert Settings(RUNS_AGENTS=" deep , claude-sdk,deep").runs_agents == (
        NATIVE_AGENT,
        "deep",
        "claude-sdk",
    )


def test_runs_agents_accepts_the_former_native_id() -> None:
    """H38: a deploy's `.env` saying `standard` keeps booting — the same
    agents, `native` among them — and is told once at startup."""
    assert Settings(RUNS_AGENTS="standard").runs_agents == (NATIVE_AGENT,)
    settings = Settings(RUNS_AGENTS="standard,deep,native")
    assert settings.runs_agents == (NATIVE_AGENT, "deep")
    assert settings.runs_agents_aliases == ("standard",)
    assert Settings(RUNS_AGENTS="native,deep").runs_agents_aliases == ()
    assert served_agents(settings) == (NATIVE_AGENT, "deep")
    with structlog.testing.capture_logs() as logs:
        harnesses = agents.build_agent_harnesses(Settings(RUNS_AGENTS="standard"))
    assert set(harnesses.by_agent) == {NATIVE_AGENT}
    assert [e for e in logs if e["event"] == "runs.agent_alias"] == [
        {
            "event": "runs.agent_alias",
            "log_level": "warning",
            "agent": "standard",
            "serves": "native",
            "hint": "RUNS_AGENTS: `standard` is a former id; list `native`",
        }
    ]


def test_an_unknown_runs_agents_id_refuses_boot() -> None:
    with pytest.raises(ValidationError, match="RUNS_AGENTS"):
        Settings(RUNS_AGENTS="native,deepagents")


def test_served_is_enabled_and_implemented() -> None:
    # `deep` (wave 4, its extra installed: the dev group has it) and
    # `claude-sdk` (wave 6) have harnesses: served when enabled.
    assert served_agents(Settings(RUNS_AGENTS="native,deep,claude-sdk")) == (
        NATIVE_AGENT,
        "deep",
        "claude-sdk",
    )
    assert served_agents(Settings(RUNS_AGENTS="claude-sdk")) == (NATIVE_AGENT, "claude-sdk")
    assert served_agents(Settings(RUNS_AGENTS="deep")) == (NATIVE_AGENT, "deep")
    assert served_agents(Settings()) == (NATIVE_AGENT,)  # both are opt-in
    # The test agent exists only under the stub harness.
    assert served_agents(Settings(RUNS_AGENTS="stub-alt")) == (NATIVE_AGENT,)
    assert served_agents(Settings(RUNS_AGENTS="stub-alt", RUNS_STUB_HARNESS=True)) == (
        NATIVE_AGENT,
        STUB_ALT_AGENT,
    )
    assert served_agents(Settings(RUNS_STUB_HARNESS=True)) == (NATIVE_AGENT,)


# --- which agents a model offers ------------------------------------------------------

_PAIR = {
    "routing": {"strong": "anthropic/a", "weak": "openai/b"},
    "models": [
        {"id": "anthropic/a", "agents": ["deep", "claude-sdk"]},
        {"id": "openai/b", "agents": ["claude-sdk"]},
        {"id": "openai/c"},
    ],
}


def test_agents_for_model_native_first_then_catalog_agents_that_are_served() -> None:
    allowlist = parse_allowlist(_PAIR, default_model="anthropic/a")
    served = (NATIVE_AGENT, "claude-sdk", "deep")
    assert agents_for_model("anthropic/a", allowlist=allowlist, served=served) == [
        "native",
        "deep",
        "claude-sdk",
    ]
    assert agents_for_model("openai/c", allowlist=allowlist, served=served) == ["native"]
    assert agents_for_model("anthropic/a", allowlist=allowlist, served=(NATIVE_AGENT,)) == [
        "native"
    ]
    # `auto`: what both models of the pair offer.
    assert agents_for_model("auto", allowlist=allowlist, served=served) == [
        "native",
        "claude-sdk",
    ]


def test_the_test_agent_is_offered_for_every_model_when_served() -> None:
    allowlist = parse_allowlist(_PAIR, default_model="anthropic/a")
    served = (NATIVE_AGENT, STUB_ALT_AGENT)
    assert agents_for_model("openai/c", allowlist=allowlist, served=served) == [
        "native",
        "stub-alt",
    ]


# --- check_agent ----------------------------------------------------------------------


def _check(agent: str | None, **kw: Any) -> str:
    allowlist = parse_allowlist(_PAIR, default_model="anthropic/a")
    return check_agent(
        agent,
        model=kw.get("model"),
        mode=kw.get("mode", "interactive"),
        allowlist=allowlist,
        served=kw.get("served", (NATIVE_AGENT, "deep")),
        known=kw.get("known", CATALOG_AGENTS),
    )


def _refusal(agent: str | None, **kw: Any) -> str:
    with pytest.raises(AgentRefused) as info:
        _check(agent, **kw)
    assert info.value.to_detail()["message"]
    return info.value.code


def test_check_agent_absent_or_native_is_native_in_any_mode() -> None:
    assert _check(None) == "native"
    assert _check("native", mode="background") == "native"


def test_check_agent_reads_the_former_native_id_as_native() -> None:
    """H38: an old browser tab sending `standard` starts a native run, in
    any mode (a background run on it is not refused)."""
    assert _check("standard") == "native"
    assert _check("standard", mode="background") == "native"


def test_check_agent_picks_an_offered_agent() -> None:
    assert _check("deep", model="anthropic/a") == "deep"
    assert _check("deep") == "deep"  # absent model → the default (anthropic/a)


def test_check_agent_refusals() -> None:
    assert _refusal("deepagents") == "unknown_agent"
    assert _refusal("stub-alt") == "unknown_agent"  # not known without the stub harness
    # Known, but this model doesn't offer it / the deploy doesn't serve it.
    assert _refusal("deep", model="openai/c") == "agent_unavailable"
    assert _refusal("claude-sdk", model="anthropic/a") == "agent_unavailable"
    assert _refusal("deep", model="auto") == "agent_unavailable"  # openai/b lacks it
    # H3: trials are interactive only.
    assert _refusal("deep", model="anthropic/a", mode="background") == "agent_interactive_only"


# --- GET /v1/models ------------------------------------------------------------------


def _models(monkeypatch: pytest.MonkeyPatch, **env: str) -> list[dict[str, Any]]:
    for key in (
        "AI_GATEWAY_API_KEY",
        "OPENROUTER_API_KEY",
        "MINIMAX_CN_API_KEY",
        "OLLAMA_BASE_URL",
    ):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    get_model_allowlist.cache_clear()
    try:
        with TestClient(create_app(enable_poller=False)) as client:
            r = client.get("/v1/models")
    finally:
        get_settings.cache_clear()
        get_model_allowlist.cache_clear()
    assert r.status_code == 200
    models: list[dict[str, Any]] = r.json()["models"]
    return models


def test_models_list_native_only_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="", RUNS_STUB_HARNESS="false")
    assert models and all(m["agents"] == ["native"] for m in models)


def test_models_list_no_agent_where_the_catalog_offers_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Enabled but not offered by the catalog for the model: still only
    # `native` there (the Gemini / OpenAI models list no agents).
    raw = json.loads(find_models_config().read_text())  # type: ignore[union-attr]
    bare = {m["id"] for m in raw["models"] if not m.get("agents")}
    models = _models(monkeypatch, RUNS_AGENTS="native,deep,claude-sdk", RUNS_STUB_HARNESS="false")
    assert all(m["agents"] == ["native"] for m in models if m["id"] in bare)


def test_models_list_deep_on_the_models_that_list_it_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = json.loads(find_models_config().read_text())  # type: ignore[union-attr]
    listing = {m["id"] for m in raw["models"] if "deep" in m.get("agents", [])}
    models = _models(monkeypatch, RUNS_AGENTS="native,deep", RUNS_STUB_HARNESS="false")
    assert models
    for m in models:
        assert m["agents"] == (["native", "deep"] if m["id"] in listing else ["native"])


def test_models_list_both_trial_agents_in_catalog_order_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="native,claude-sdk,deep", RUNS_STUB_HARNESS="false")
    by_id = {m["id"]: m["agents"] for m in models}
    # Catalog order (`deep`, `claude-sdk`), not `RUNS_AGENTS` order.
    assert by_id["anthropic/claude-haiku-4.5"] == ["native", "deep", "claude-sdk"]
    assert by_id["anthropic/claude-sonnet-4.6"] == ["native", "deep", "claude-sdk"]


def test_deep_is_not_served_without_its_extra(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(agents, "deep_installed", lambda: False)
    monkeypatch.setattr(agents, "_INSTALLED", {"deep": lambda: False})
    settings = Settings(RUNS_AGENTS="native,deep")
    assert served_agents(settings) == (NATIVE_AGENT,)
    # The deploy still boots: the native harness only.
    assert set(agents.build_agent_harnesses(settings).by_agent) == {NATIVE_AGENT}
    models = _models(monkeypatch, RUNS_AGENTS="native,deep", RUNS_STUB_HARNESS="false")
    assert all(m["agents"] == ["native"] for m in models)


def test_deep_installed_reflects_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    assert agents.deep_installed() is True
    real = importlib.util.find_spec

    def missing(name: str, *a: Any) -> Any:
        return None if name == "deepagents" else real(name, *a)

    monkeypatch.setattr(importlib.util, "find_spec", missing)
    assert agents.deep_installed() is False


def test_the_deep_harness_is_built_lazily_and_shares_the_tool_budgets() -> None:
    harnesses = agents.build_agent_harnesses(Settings(RUNS_AGENTS="native,deep"))
    deep = harnesses.for_agent("deep")
    native = harnesses.native
    assert deep.name == "deep-v1" and native.name == "loop-v1"
    assert deep._budget is native._budget  # type: ignore[attr-defined]


def test_the_claude_sdk_harness_shares_the_tool_budgets() -> None:
    harnesses = agents.build_agent_harnesses(Settings(RUNS_AGENTS="native,deep,claude-sdk"))
    capped = harnesses.for_agent("claude-sdk")
    assert isinstance(capped, CappedHarness)
    inner = capped.inner
    assert inner._budget is harnesses.native._budget  # type: ignore[attr-defined]
    assert inner._budget is harnesses.for_agent("deep")._budget  # type: ignore[attr-defined]


def test_claude_sdk_without_its_extra_stops_boot_saying_how_to_build_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H11: the extra is opt-in in the image; listing the agent without it
    stops the service at boot, naming the build arg."""
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    with pytest.raises(RuntimeError, match=r'AGENT_PY_EXTRAS="deep claude-sdk"'):
        agents.build_agent_harnesses(Settings(RUNS_AGENTS="native,claude-sdk"))


def test_models_list_claude_sdk_where_the_catalog_offers_it_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wave 6: `RUNS_AGENTS=native,claude-sdk` serves it on the catalog
    models listing it (here the Anthropic ones: only those are served)."""
    models = _models(monkeypatch, RUNS_AGENTS="native,claude-sdk", RUNS_STUB_HARNESS="false")
    by_id = {m["id"]: m["agents"] for m in models}
    assert by_id["anthropic/claude-haiku-4.5"] == ["native", "claude-sdk"]
    assert by_id["anthropic/claude-sonnet-4.6"] == ["native", "claude-sdk"]
    assert all(a == ["native"] for mid, a in by_id.items() if mid not in _CLAUDE_SDK_MODELS)
    # Not enabled → not offered, whatever the catalog says.
    models = _models(monkeypatch, RUNS_AGENTS="native", RUNS_STUB_HARNESS="false")
    assert all(m["agents"] == ["native"] for m in models)


_CLAUDE_SDK_MODELS = {"anthropic/claude-haiku-4.5", "anthropic/claude-sonnet-4.6"}


def test_models_list_the_test_agent_under_the_stub_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="native,stub-alt", RUNS_STUB_HARNESS="true")
    assert all(m["agents"] == ["native", "stub-alt"] for m in models)


# --- POST /v1/runs ---------------------------------------------------------------------


def _services(**overrides: Any) -> RunServices:
    values: dict[str, Any] = {
        "SUPABASE_JWT_SECRET": SECRET,
        "RUNS_STUB_HARNESS": True,
        "RUNS_AGENTS": "native,stub-alt",
        "RUNS_RATE_PER_MINUTE": 1000,
        "RUNS_ANONYMOUS_RATE_PER_MINUTE": 1000,
        "RUNS_ANONYMOUS_MAX_CONCURRENT": 100,
        **overrides,
    }
    return build_run_services(Settings(**values), None)


@pytest.fixture
def services() -> RunServices:
    return _services()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, services: RunServices) -> Iterator[TestClient]:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    app = create_app(enable_poller=False)
    app.dependency_overrides[wiring.get_run_services] = lambda: services
    with TestClient(app) as c:
        yield c


def _body(**fp: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "threadId": str(uuid.uuid4()),
        "runId": str(uuid.uuid4()),
        "messages": [{"id": "m1", "role": "user", "content": "hello"}],
    }
    if fp:
        body["forwardedProps"] = fp
    return body


def _final_text(text: str) -> str:
    for block in text.strip().split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data: "):
                data = json.loads(line[6:])
                if data["type"] == "RUN_FINISHED":
                    return str(data["result"]["text"])
    raise AssertionError(f"no RUN_FINISHED in {text!r}")


def test_no_agent_runs_the_native_harness(client: TestClient, services: RunServices) -> None:
    body = _body()
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("native", "stub")


def test_the_former_native_id_runs_and_is_recorded_as_native(
    client: TestClient, services: RunServices
) -> None:
    body = _body(agent="standard")
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("native", "stub")


def test_the_alt_agent_runs_its_own_harness(client: TestClient, services: RunServices) -> None:
    body = _body(agent="stub-alt")
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub-alt reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("stub-alt", "stub-alt")


def test_a_signed_in_alt_run_is_recorded_too(client: TestClient, services: RunServices) -> None:
    body = _body(agent="stub-alt")
    r = client.post("/v1/runs", json=body, headers=_auth())
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub-alt reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("stub-alt", "stub-alt")


@pytest.mark.parametrize(
    ("fp", "code"),
    [
        ({"agent": "deepagents"}, "unknown_agent"),
        ({"agent": "deep"}, "agent_unavailable"),
        ({"agent": "claude-sdk", "model": "anthropic/claude-sonnet-4.6"}, "agent_unavailable"),
    ],
)
def test_refused_agents_are_400_and_create_nothing(
    client: TestClient, services: RunServices, fp: dict[str, Any], code: str
) -> None:
    body = _body(**fp)
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 400
    assert r.json()["code"] == code
    assert r.json()["message"]
    assert "x-run-token" not in r.headers
    assert not services.memory_repo.contains(body["runId"])


def test_a_non_native_agent_on_a_background_run_is_refused(client: TestClient) -> None:
    body = _body(agent="stub-alt", mode="background", goal="g", maxSteps=1)
    r = client.post("/v1/runs", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "agent_interactive_only"


@pytest.fixture
def deep_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, RunServices]]:
    """`deep` served under the stub: the real deepagents graph over the
    model-free transport (`deep_harness.stub_client_factory`)."""
    services = _services(RUNS_AGENTS="native,deep")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    app = create_app(enable_poller=False)
    app.dependency_overrides[wiring.get_run_services] = lambda: services
    with TestClient(app) as c:
        yield c, services


@pytest.mark.parametrize("signed_in", [False, True])
def test_the_deep_agent_runs_the_deepagents_harness(
    deep_client: tuple[TestClient, RunServices], signed_in: bool
) -> None:
    client, services = deep_client
    body = _body(agent="deep", model="anthropic/claude-haiku-4.5")
    r = client.post("/v1/runs", json=body, headers=_auth() if signed_in else {})
    assert r.status_code == 200
    assert _final_text(r.text) == "Deep stub reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("deep", "deep-v1")


def test_deep_is_refused_for_a_model_that_does_not_list_it(
    deep_client: tuple[TestClient, RunServices],
) -> None:
    client, _ = deep_client
    r = client.post("/v1/runs", json=_body(agent="deep", model="openai/gpt-5.5"))
    assert r.status_code == 400
    assert r.json()["code"] in ("agent_unavailable", "unknown_model")


def test_deep_on_a_background_run_is_refused(deep_client: tuple[TestClient, RunServices]) -> None:
    client, services = deep_client
    body = _body(
        agent="deep", model="anthropic/claude-haiku-4.5", mode="background", goal="g", maxSteps=1
    )
    r = client.post("/v1/runs", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "agent_interactive_only"
    assert not services.memory_repo.contains(body["runId"])


def test_the_alt_agent_is_unknown_without_the_stub_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    services = _services(RUNS_STUB_HARNESS=False, ANTHROPIC_API_KEY="k")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    app = create_app(enable_poller=False)
    app.dependency_overrides[wiring.get_run_services] = lambda: services
    with TestClient(app) as c:
        r = c.post("/v1/runs", json=_body(agent="stub-alt"))
    assert r.status_code == 400
    assert r.json()["code"] == "unknown_agent"


def test_a_capped_agent_with_no_free_session_is_503_harness_busy(
    client: TestClient, services: RunServices
) -> None:
    """H16: the slot is reserved before the run is created — none free is
    `503 harness_busy` with no row; it frees when the run ends."""
    capped = CappedHarness(services.harnesses.for_agent(STUB_ALT_AGENT), max_sessions=1)
    by_agent = dict(services.harnesses.by_agent)
    by_agent[STUB_ALT_AGENT] = capped
    object.__setattr__(services, "harnesses", AgentHarnesses(by_agent=by_agent))
    held = capped.reserve()
    assert held is not None
    body = _body(agent="stub-alt")
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 503
    assert r.json()["code"] == "harness_busy"
    assert not services.memory_repo.contains(body["runId"])
    # Other agents are not capped by it.
    assert client.post("/v1/runs", json=_body()).status_code == 200
    held.release()
    body = _body(agent="stub-alt")
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub-alt reply to: hello"
    assert capped.live == 0  # released when the run ended
    # A refused start releases its slot too (here: a run id taken by another thread).
    retry = dict(body, threadId=str(uuid.uuid4()))
    assert client.post("/v1/runs", json=retry).status_code == 409
    assert capped.live == 0


def test_an_empty_agent_is_a_validation_error(client: TestClient) -> None:
    assert client.post("/v1/runs", json=_body(agent="")).status_code == 422


# --- H26: a resume runs on the paused run's agent ------------------------------


def _pause(client: TestClient, **fp: Any) -> tuple[str, str, str, dict[str, str]]:
    """Start a run that pauses on one approval; its thread, id, interrupt id
    and the headers that own it."""
    body = _body(conformance={"outcome": "interrupt"}, **fp)
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    finished = next(
        json.loads(line[6:])
        for block in r.text.strip().split("\n\n")
        for line in block.split("\n")
        if line.startswith("data: ") and json.loads(line[6:])["type"] == "RUN_FINISHED"
    )
    interrupt_id = finished["outcome"]["interrupts"][0]["id"]
    return body["threadId"], body["runId"], interrupt_id, {"X-Run-Token": r.headers["x-run-token"]}


def _resume(
    client: TestClient,
    thread: str,
    prev: str,
    interrupt_id: str,
    headers: dict[str, str],
    **fp: Any,
) -> tuple[Any, str]:
    body = _body(previousRunId=prev, **fp)
    body["threadId"] = thread
    body["resume"] = [
        {"interruptId": interrupt_id, "status": "resolved", "payload": {"approved": True}}
    ]
    return client.post("/v1/runs", json=body, headers=headers), body["runId"]


def test_a_resume_runs_on_the_paused_runs_agent(client: TestClient, services: RunServices) -> None:
    thread, prev, interrupt_id, headers = _pause(client, agent="stub-alt")

    r, run_id = _resume(client, thread, prev, interrupt_id, headers)  # no agent named

    assert r.status_code == 200
    assert _final_text(r.text).startswith("Stub-alt resumed")
    assert services.memory_repo.agent_of(run_id) == ("stub-alt", "stub-alt")


def test_a_resume_ignores_the_agent_it_names(client: TestClient, services: RunServices) -> None:
    thread, prev, interrupt_id, headers = _pause(client)  # paused on native

    r, run_id = _resume(client, thread, prev, interrupt_id, headers, agent="stub-alt")

    assert r.status_code == 200
    assert _final_text(r.text).startswith("Resumed")
    assert services.memory_repo.agent_of(run_id) == ("native", "stub")


def test_a_run_paused_before_h38_resumes_on_native(
    client: TestClient, services: RunServices
) -> None:
    """A stored run recorded `standard` (rows are not rewritten, H38): its
    resume runs on the native harness and records `native`."""
    thread, prev, interrupt_id, headers = _pause(client)
    asyncio.run(services.memory_repo.record_agent(prev, agent="standard", handler="stub"))
    assert services.memory_repo.agent_of(prev) == ("standard", "stub")

    r, run_id = _resume(client, thread, prev, interrupt_id, headers)

    assert r.status_code == 200
    assert _final_text(r.text).startswith("Resumed")
    assert services.memory_repo.agent_of(run_id) == ("native", "stub")


def test_a_resume_ignores_an_unknown_agent_it_names(
    client: TestClient, services: RunServices
) -> None:
    thread, prev, interrupt_id, headers = _pause(client, agent="stub-alt")

    r, run_id = _resume(client, thread, prev, interrupt_id, headers, agent="no-such-agent")

    assert r.status_code == 200
    assert services.memory_repo.agent_of(run_id) == ("stub-alt", "stub-alt")
