"""Which agent (harness) runs a run — harness trials wave 3 (H2/H3/H12/H13).

* the catalog's per-model `agents` (validated at boot: only known ids);
* `RUNS_AGENTS` (the agents the deploy offers; unknown ids stop boot);
* served = enabled AND implemented (`deep` / `claude-sdk` are reserved,
  never served yet; `stub-alt` exists only under `RUNS_STUB_HARNESS`);
* `GET /v1/models` lists `agents` per model, `standard` first;
* `POST /v1/runs` picks the harness by `forwardedProps.agent`, refusing
  `unknown_agent` / `agent_unavailable` / `agent_interactive_only`
  (400, nothing created) and records the agent on the run.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent_py.agent_ids import CATALOG_AGENTS, STANDARD_AGENT, STUB_ALT_AGENT
from agent_py.main import create_app
from agent_py.model_allowlist import (
    ModelConfigError,
    find_models_config,
    get_model_allowlist,
    parse_allowlist,
)
from agent_py.runs import wiring
from agent_py.runs.agents import (
    AgentRefused,
    agents_for_model,
    check_agent,
    served_agents,
)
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
    """Only the catalog ids (`standard`, `deep`, `claude-sdk`) — the test
    agent never comes from the catalog."""
    with pytest.raises(ModelConfigError, match="agents"):
        parse_allowlist(_catalog(a=agents), default_model="anthropic/a")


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


def test_runs_agents_defaults_to_standard() -> None:
    assert Settings().runs_agents == (STANDARD_AGENT,)
    assert Settings(RUNS_AGENTS="").runs_agents == (STANDARD_AGENT,)


def test_runs_agents_is_a_comma_list_and_standard_is_always_in_it() -> None:
    assert Settings(RUNS_AGENTS=" deep , claude-sdk,deep").runs_agents == (
        STANDARD_AGENT,
        "deep",
        "claude-sdk",
    )


def test_an_unknown_runs_agents_id_refuses_boot() -> None:
    with pytest.raises(ValidationError, match="RUNS_AGENTS"):
        Settings(RUNS_AGENTS="standard,deepagents")


def test_served_is_enabled_and_implemented() -> None:
    # Reserved ids have no harness yet: enabled, still not served.
    assert served_agents(Settings(RUNS_AGENTS="standard,deep,claude-sdk")) == (STANDARD_AGENT,)
    # The test agent exists only under the stub harness.
    assert served_agents(Settings(RUNS_AGENTS="stub-alt")) == (STANDARD_AGENT,)
    assert served_agents(Settings(RUNS_AGENTS="stub-alt", RUNS_STUB_HARNESS=True)) == (
        STANDARD_AGENT,
        STUB_ALT_AGENT,
    )
    assert served_agents(Settings(RUNS_STUB_HARNESS=True)) == (STANDARD_AGENT,)


# --- which agents a model offers ------------------------------------------------------

_PAIR = {
    "routing": {"strong": "anthropic/a", "weak": "openai/b"},
    "models": [
        {"id": "anthropic/a", "agents": ["deep", "claude-sdk"]},
        {"id": "openai/b", "agents": ["claude-sdk"]},
        {"id": "openai/c"},
    ],
}


def test_agents_for_model_standard_first_then_catalog_agents_that_are_served() -> None:
    allowlist = parse_allowlist(_PAIR, default_model="anthropic/a")
    served = (STANDARD_AGENT, "claude-sdk", "deep")
    assert agents_for_model("anthropic/a", allowlist=allowlist, served=served) == [
        "standard",
        "deep",
        "claude-sdk",
    ]
    assert agents_for_model("openai/c", allowlist=allowlist, served=served) == ["standard"]
    assert agents_for_model("anthropic/a", allowlist=allowlist, served=(STANDARD_AGENT,)) == [
        "standard"
    ]
    # `auto`: what both models of the pair offer.
    assert agents_for_model("auto", allowlist=allowlist, served=served) == [
        "standard",
        "claude-sdk",
    ]


def test_the_test_agent_is_offered_for_every_model_when_served() -> None:
    allowlist = parse_allowlist(_PAIR, default_model="anthropic/a")
    served = (STANDARD_AGENT, STUB_ALT_AGENT)
    assert agents_for_model("openai/c", allowlist=allowlist, served=served) == [
        "standard",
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
        served=kw.get("served", (STANDARD_AGENT, "deep")),
        known=kw.get("known", CATALOG_AGENTS),
    )


def _refusal(agent: str | None, **kw: Any) -> str:
    with pytest.raises(AgentRefused) as info:
        _check(agent, **kw)
    assert info.value.to_detail()["message"]
    return info.value.code


def test_check_agent_absent_or_standard_is_standard_in_any_mode() -> None:
    assert _check(None) == "standard"
    assert _check("standard", mode="background") == "standard"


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


def test_models_list_standard_only_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="", RUNS_STUB_HARNESS="false")
    assert models and all(m["agents"] == ["standard"] for m in models)


def test_models_list_reserved_agents_never_until_implemented(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="standard,deep,claude-sdk", RUNS_STUB_HARNESS="false")
    assert all(m["agents"] == ["standard"] for m in models)


def test_models_list_the_test_agent_under_the_stub_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    models = _models(monkeypatch, RUNS_AGENTS="standard,stub-alt", RUNS_STUB_HARNESS="true")
    assert all(m["agents"] == ["standard", "stub-alt"] for m in models)


# --- POST /v1/runs ---------------------------------------------------------------------


def _services(**overrides: Any) -> RunServices:
    values: dict[str, Any] = {
        "SUPABASE_JWT_SECRET": SECRET,
        "RUNS_STUB_HARNESS": True,
        "RUNS_AGENTS": "standard,stub-alt",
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


def test_no_agent_runs_the_standard_harness(client: TestClient, services: RunServices) -> None:
    body = _body()
    r = client.post("/v1/runs", json=body)
    assert r.status_code == 200
    assert _final_text(r.text) == "Stub reply to: hello"
    assert services.memory_repo.agent_of(body["runId"]) == ("standard", "stub")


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


def test_a_non_standard_agent_on_a_background_run_is_refused(client: TestClient) -> None:
    body = _body(agent="stub-alt", mode="background", goal="g", maxSteps=1)
    r = client.post("/v1/runs", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "agent_interactive_only"


def test_the_alt_agent_is_unknown_without_the_stub_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    services = _services(RUNS_STUB_HARNESS=False, ANTHROPIC_API_KEY="k")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    app = create_app(enable_poller=False)
    app.dependency_overrides[wiring.get_run_services] = lambda: services
    with TestClient(app) as c:
        r = c.post("/v1/runs", json=_body(agent="stub-alt"))
    assert r.status_code == 400
    assert r.json()["code"] == "unknown_agent"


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
    thread, prev, interrupt_id, headers = _pause(client)  # paused on standard

    r, run_id = _resume(client, thread, prev, interrupt_id, headers, agent="stub-alt")

    assert r.status_code == 200
    assert _final_text(r.text).startswith("Resumed")
    assert services.memory_repo.agent_of(run_id) == ("standard", "stub")


def test_a_resume_ignores_an_unknown_agent_it_names(
    client: TestClient, services: RunServices
) -> None:
    thread, prev, interrupt_id, headers = _pause(client, agent="stub-alt")

    r, run_id = _resume(client, thread, prev, interrupt_id, headers, agent="no-such-agent")

    assert r.status_code == 200
    assert services.memory_repo.agent_of(run_id) == ("stub-alt", "stub-alt")
