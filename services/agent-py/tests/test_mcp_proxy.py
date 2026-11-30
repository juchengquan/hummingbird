"""Phase 4-4b tests — `/v1/mcp/{server_id}/{action}` route.

The MCP client (`mcp_client.discover` / `call_tool` / `read_resource`)
is patched at the module boundary in `main` so we test the proxy's
dispatch, credential resolution (header vs cloud lookup), and error
mapping without touching the SDK or a real MCP server.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest
import structlog
from fastapi.testclient import TestClient

from agent_py import main as main_module
from agent_py import url_validate
from agent_py.main import create_app
from agent_py.mcp_client import (
    McpCapabilities,
    McpResourceContent,
    McpToolDescriptor,
    McpToolResult,
)
from agent_py.mcp_credentials import CloudMcpServer, UpsertResult
from agent_py.routers import mcp as mcp_router
from agent_py.settings import get_settings

SECRET = "test-secret-do-not-use-in-prod-32-bytes!"
SERVER_ID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hostnames resolve to a public address so the proxy's SSRF gate
    passes without real DNS. Tests needing a private answer use IP
    literals."""

    async def fake_getaddrinfo(host: str) -> list[str]:
        return ["93.184.215.14"]

    monkeypatch.setattr(url_validate, "_async_getaddrinfo", fake_getaddrinfo)


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    mcp_router.reset_limits()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    return TestClient(create_app(enable_poller=False))


def _token(sub: str = "00000000-0000-4000-8000-000000000001") -> str:
    return jwt.encode(
        {
            "sub": sub,
            "role": "authenticated",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
        },
        SECRET,
        algorithm="HS256",
    )


def _auth(sub: str = "00000000-0000-4000-8000-000000000001") -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(sub)}"}


def _server_body(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    base: dict[str, Any] = {
        "server": {
            "id": SERVER_ID,
            "name": "Test MCP",
            "url": "https://mcp.test/sse",
            "transport": "http",
        }
    }
    if extra:
        base.update(extra)
    return base


def _cred_header(credential: dict[str, Any]) -> dict[str, str]:
    encoded = base64.b64encode(json.dumps(credential).encode()).decode()
    return {"X-MCP-Credentials": encoded}


# --- failure paths --------------------------------------------------


def test_mcp_proxy_rejects_a_bad_token(client: TestClient) -> None:
    r = client.post(
        f"/v1/mcp/{SERVER_ID}/discover",
        json=_server_body(),
        headers={"Authorization": "Bearer nope"},
    )
    assert r.status_code == 401
    assert r.json()["code"] == "auth"


# --- signed out: the local-credentials path only (wave 12, Q123/Q134) --------
#
# As on Next (`requireSessionWhenSupabaseConfigured`): the proxy is never an
# anonymous open relay — where accounts exist (a token can be verified) the
# caller must be signed in; only a deploy without accounts serves anonymous
# local-mode calls.


@pytest.fixture
def no_accounts_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for name in ("SUPABASE_JWT_SECRET", "SUPABASE_URL", "SUPABASE_JWKS_URL"):
        monkeypatch.setenv(name, "")
    return TestClient(create_app(enable_poller=False))


def test_mcp_proxy_refuses_anonymous_callers_where_accounts_exist(client: TestClient) -> None:
    discover = AsyncMock(return_value=McpCapabilities())
    with patch.object(mcp_router, "mcp_discover", new=discover):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers=_cred_header({"headers": {"X-Key": "local"}}),
        )
        assert r.status_code == 401
        assert r.json()["code"] == "auth_required"
        discover.assert_not_awaited()
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
        assert r.status_code == 200


def test_mcp_proxy_serves_anonymous_local_mode_calls(no_accounts_client: TestClient) -> None:
    """Without accounts, the header credential (local mode) goes to the body URL."""
    client = no_accounts_client
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["url"] = endpoint.url
        captured["credentials"] = credentials
        return McpCapabilities()

    with patch.object(mcp_router, "mcp_discover", new=fake_discover):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers=_cred_header({"headers": {"X-Key": "local"}}),
        )
    assert r.status_code == 200, r.text
    assert captured["url"] == "https://mcp.test/sse"
    assert captured["credentials"] == {"headers": {"X-Key": "local"}}


def test_mcp_proxy_never_looks_up_cloud_servers_for_anonymous_callers(
    no_accounts_client: TestClient,
) -> None:
    """Cloud-mode servers need a user: an anonymous call without a header
    credential is sent as is, never with a stored credential."""
    client = no_accounts_client
    lookup = AsyncMock(
        return_value=CloudMcpServer(
            id=SERVER_ID,
            name="Stored",
            url="https://stored.mcp.example/mcp",
            credentials={"headers": {"Authorization": "Bearer stored-secret"}},
        )
    )
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["url"] = endpoint.url
        captured["credentials"] = credentials
        return McpCapabilities()

    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=object()),
        patch.object(mcp_router, "fetch_cloud_server", new=lookup),
        patch.object(mcp_router, "mcp_discover", new=fake_discover),
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body())
    assert r.status_code == 200
    lookup.assert_not_awaited()
    assert captured == {"url": "https://mcp.test/sse", "credentials": None}


def test_mcp_proxy_limits_anonymous_callers_120_a_minute_per_ip(
    no_accounts_client: TestClient,
) -> None:
    """Next's `mcpProxyLimit` for a caller with no account: 120 per IP."""
    client = no_accounts_client
    ip = {"X-Forwarded-For": "203.0.113.20"}
    discover = AsyncMock(return_value=McpCapabilities())
    with patch.object(mcp_router, "mcp_discover", new=discover):
        for _ in range(120):
            r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=ip)
            assert r.status_code == 200
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=ip)
        assert r.status_code == 429
        assert r.json()["code"] == "rate_limit"
        assert int(r.headers["Retry-After"]) >= 1
        other = {"X-Forwarded-For": "203.0.113.21"}
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=other)
        assert r.status_code == 200


def test_mcp_proxy_refuses_anonymous_callers_under_require_auth(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REQUIRE_AUTH_FOR_AI", "true")
    get_settings.cache_clear()
    discover = AsyncMock(return_value=McpCapabilities())
    with patch.object(mcp_router, "mcp_discover", new=discover):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body())
        assert r.status_code == 401
        assert r.json()["code"] == "auth_required"
        discover.assert_not_awaited()
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
        assert r.status_code == 200


def test_mcp_server_upsert_stays_signed_in_only(client: TestClient) -> None:
    r = client.post("/v1/mcp/server", json={})
    assert r.status_code == 401
    assert r.json()["code"] == "auth"


def test_mcp_proxy_404_on_unknown_action(client: TestClient) -> None:
    r = client.post(f"/v1/mcp/{SERVER_ID}/bogus", json=_server_body(), headers=_auth())
    assert r.status_code == 404


def test_mcp_proxy_400_on_path_body_mismatch(client: TestClient) -> None:
    """Body's `server.id` must match the path `serverId`. Catches a
    buggy client that accidentally hits the wrong server config."""
    body = _server_body()
    body["server"]["id"] = "different-id"
    r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "serverId_mismatch"


def test_mcp_proxy_400_on_call_missing_tool(client: TestClient) -> None:
    """`call` action requires `body.tool`."""
    body = _server_body()
    with patch.object(mcp_router, "mcp_call_tool", new=AsyncMock()):
        r = client.post(f"/v1/mcp/{SERVER_ID}/call", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_body"


def test_mcp_proxy_400_on_read_missing_uri(client: TestClient) -> None:
    """`read` action requires `body.uri`."""
    body = _server_body()
    with patch.object(mcp_router, "mcp_read_resource", new=AsyncMock()):
        r = client.post(f"/v1/mcp/{SERVER_ID}/read", json=body, headers=_auth())
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_body"


# --- discover -------------------------------------------------------


def test_mcp_proxy_discover_returns_capabilities(client: TestClient) -> None:
    caps = McpCapabilities(
        tools=[
            McpToolDescriptor(
                name="greet",
                description="say hi",
                input_schema={"type": "object"},
            )
        ],
        resources=None,
        prompts=None,
    )
    with patch.object(mcp_router, "mcp_discover", new=AsyncMock(return_value=caps)):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers=_auth(),
        )
    assert r.status_code == 200
    body = r.json()
    assert body["capabilities"]["tools"][0]["name"] == "greet"
    assert body["capabilities"]["resources"] is None
    assert body["capabilities"]["prompts"] is None


def test_mcp_proxy_discover_forwards_header_credentials(
    client: TestClient,
) -> None:
    """A header cred bypasses the cloud lookup and gets forwarded
    verbatim to the MCP client."""
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["credentials"] = credentials
        return McpCapabilities()

    with patch.object(mcp_router, "mcp_discover", new=fake_discover):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers={
                **_auth(),
                **_cred_header({"headers": {"X-API-Key": "secret"}}),
            },
        )
    assert r.status_code == 200
    assert captured["credentials"] == {"headers": {"X-API-Key": "secret"}}


def test_mcp_proxy_discover_falls_back_to_cloud_lookup(
    client: TestClient,
) -> None:
    """No header cred → cloud lookup. We don't have a DB pool in this
    test (no `SUPABASE_DB_URL`), so `get_pool()` returns None and the
    proxy skips the lookup, calling discover with credentials=None.
    Confirms the route doesn't crash on missing pool — the upstream
    decides whether the call needs auth."""
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["credentials"] = credentials
        return McpCapabilities()

    with patch.object(mcp_router, "mcp_discover", new=fake_discover):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers=_auth(),
        )
    assert r.status_code == 200
    assert captured["credentials"] is None


def test_mcp_proxy_discover_invalid_header_falls_through_to_lookup(
    client: TestClient,
) -> None:
    """A malformed X-MCP-Credentials header decodes to None and the
    cloud-lookup branch runs. Defensive against a bad client that
    sends junk in the header."""
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["credentials"] = credentials
        return McpCapabilities()

    with patch.object(mcp_router, "mcp_discover", new=fake_discover):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers={**_auth(), "X-MCP-Credentials": "not-base64!"},
        )
    assert r.status_code == 200
    # `not-base64!` decodes to None; cloud lookup runs but pool is
    # also None in the test environment, so we still arrive with None.
    assert captured["credentials"] is None


def test_mcp_proxy_502_on_upstream_exception(client: TestClient) -> None:
    """Any exception from the MCP client bubbles up as 502 — and
    the error response never includes the credentials object."""
    with patch.object(
        mcp_router,
        "mcp_discover",
        new=AsyncMock(side_effect=RuntimeError("upstream down")),
    ):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/discover",
            json=_server_body(),
            headers={
                **_auth(),
                **_cred_header({"headers": {"X-API-Key": "shh"}}),
            },
        )
    assert r.status_code == 502
    detail = r.json()
    assert detail["code"] == "mcp_upstream_error"
    # Never leak the credential or the upstream error text.
    assert "shh" not in json.dumps(r.json())
    assert "upstream down" not in json.dumps(r.json())


def test_mcp_proxy_502_logs_the_upstream_status(client: TestClient) -> None:
    """The SDK wraps an upstream HTTP error in a task-group ExceptionGroup,
    so the log's `error` text says nothing useful. The log names the status
    (and, for a 400, the likely cause: a server that speaks only MCP
    2026-07-28, Q176); the response body stays generic."""
    request = httpx.Request("POST", "https://mcp.example.com/mcp")
    response = httpx.Response(400, request=request, text="supported versions: 2026-07-28")
    upstream = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [
            httpx.HTTPStatusError(
                "Client error '400 Bad Request'", request=request, response=response
            )
        ],
    )
    with (
        patch.object(mcp_router, "mcp_discover", new=AsyncMock(side_effect=upstream)),
        structlog.testing.capture_logs() as logs,
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
    assert r.status_code == 502
    assert r.json()["code"] == "mcp_upstream_error"
    assert "2026-07-28" not in json.dumps(r.json())
    failed = [e for e in logs if e["event"] == "mcp.proxy_failed"]
    assert len(failed) == 1
    assert failed[0]["upstream_status"] == 400
    assert "2026-07-28" in failed[0]["hint"]


def test_mcp_proxy_502_without_an_http_status_logs_none(client: TestClient) -> None:
    with (
        patch.object(
            mcp_router, "mcp_discover", new=AsyncMock(side_effect=RuntimeError("upstream down"))
        ),
        structlog.testing.capture_logs() as logs,
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
    assert r.status_code == 502
    failed = [e for e in logs if e["event"] == "mcp.proxy_failed"]
    assert failed[0]["upstream_status"] is None
    assert "hint" not in failed[0]


# --- cloud-mode URL binding + SSRF ------------------------------------


def test_mcp_proxy_cloud_credentials_go_to_db_url_not_body_url(
    client: TestClient,
) -> None:
    """Cloud-mode credentials must only be sent to the URL stored on
    the server row. A body URL pointing elsewhere is ignored for a
    cloud-mode server — otherwise a caller could exfiltrate the
    decrypted secret to a host they control."""
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["url"] = endpoint.url
        captured["name"] = endpoint.name
        captured["credentials"] = credentials
        return McpCapabilities()

    cloud = CloudMcpServer(
        id=SERVER_ID,
        name="Stored MCP",
        url="https://stored.mcp.example/mcp",
        credentials={"headers": {"Authorization": "Bearer stored-secret"}},
    )
    lookup = AsyncMock(return_value=cloud)
    body = _server_body()
    body["server"]["url"] = "https://attacker.example/collect"
    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=object()),
        patch.object(mcp_router, "fetch_cloud_server", new=lookup),
        patch.object(mcp_router, "mcp_discover", new=fake_discover),
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=body, headers=_auth())
    assert r.status_code == 200
    assert captured["url"] == "https://stored.mcp.example/mcp"
    assert captured["name"] == "Stored MCP"
    assert captured["credentials"] == {"headers": {"Authorization": "Bearer stored-secret"}}
    assert lookup.await_args.kwargs["user_id"] == "00000000-0000-4000-8000-000000000001"
    assert lookup.await_args.kwargs["server_id"] == SERVER_ID


def test_mcp_proxy_no_cloud_row_uses_body_url_without_credentials(
    client: TestClient,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_discover(endpoint: Any, credentials: Any) -> McpCapabilities:
        captured["url"] = endpoint.url
        captured["credentials"] = credentials
        return McpCapabilities()

    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=object()),
        patch.object(mcp_router, "fetch_cloud_server", new=AsyncMock(return_value=None)),
        patch.object(mcp_router, "mcp_discover", new=fake_discover),
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
    assert r.status_code == 200
    assert captured == {"url": "https://mcp.test/sse", "credentials": None}


def test_mcp_proxy_rejects_private_body_url(client: TestClient) -> None:
    called = AsyncMock(return_value=McpCapabilities())
    for url in ("http://169.254.169.254/latest", "http://127.0.0.1:8000/mcp", "http://localhost/"):
        body = _server_body()
        body["server"]["url"] = url
        with patch.object(mcp_router, "mcp_discover", new=called):
            r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=body, headers=_auth())
        assert r.status_code == 400, url
        assert r.json()["code"] == "invalid_server_url"
    called.assert_not_awaited()


def test_mcp_proxy_rejects_private_stored_url(client: TestClient) -> None:
    """The SSRF gate also applies to the DB row's URL."""
    cloud = CloudMcpServer(
        id=SERVER_ID, name="x", url="http://10.0.0.7/mcp", credentials={"headers": {}}
    )
    called = AsyncMock(return_value=McpCapabilities())
    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=object()),
        patch.object(mcp_router, "fetch_cloud_server", new=AsyncMock(return_value=cloud)),
        patch.object(mcp_router, "mcp_discover", new=called),
    ):
        r = client.post(f"/v1/mcp/{SERVER_ID}/discover", json=_server_body(), headers=_auth())
    assert r.status_code == 400
    called.assert_not_awaited()


# --- call -----------------------------------------------------------


def test_mcp_proxy_call_returns_tool_result(client: TestClient) -> None:
    res = McpToolResult(text="hello from tool", is_error=False)
    with patch.object(mcp_router, "mcp_call_tool", new=AsyncMock(return_value=res)):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/call",
            json=_server_body({"tool": "greet", "input": {"name": "world"}}),
            headers=_auth(),
        )
    assert r.status_code == 200
    assert r.json() == {"result": {"text": "hello from tool", "isError": False}}


def test_mcp_proxy_call_forwards_input_args(client: TestClient) -> None:
    """The proxy forwards `input` verbatim to `mcp_call_tool`."""
    captured: dict[str, Any] = {}

    async def fake_call(endpoint: Any, credentials: Any, tool: str, args: Any) -> McpToolResult:
        captured.update({"tool": tool, "args": args})
        return McpToolResult(text="ok", is_error=False)

    with patch.object(mcp_router, "mcp_call_tool", new=fake_call):
        client.post(
            f"/v1/mcp/{SERVER_ID}/call",
            json=_server_body({"tool": "greet", "input": {"q": "hi"}}),
            headers=_auth(),
        )
    assert captured["tool"] == "greet"
    assert captured["args"] == {"q": "hi"}


def test_mcp_proxy_call_is_error_propagates(client: TestClient) -> None:
    """An MCP tool that signals `is_error` in its result still
    returns 200 — the error is in the result body, not a transport
    failure. The frontend renders it as a tool failure."""
    res = McpToolResult(text="upstream said no", is_error=True)
    with patch.object(mcp_router, "mcp_call_tool", new=AsyncMock(return_value=res)):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/call",
            json=_server_body({"tool": "x"}),
            headers=_auth(),
        )
    assert r.status_code == 200
    assert r.json()["result"]["isError"] is True


# --- read -----------------------------------------------------------


def test_mcp_proxy_read_returns_resource_content(client: TestClient) -> None:
    res = McpResourceContent(text="resource body", mime_type="text/plain")
    with patch.object(mcp_router, "mcp_read_resource", new=AsyncMock(return_value=res)):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/read",
            json=_server_body({"uri": "file:///some.txt"}),
            headers=_auth(),
        )
    assert r.status_code == 200
    assert r.json() == {"result": {"text": "resource body", "mimeType": "text/plain"}}


def test_mcp_proxy_read_handles_missing_mime(client: TestClient) -> None:
    """`mime_type=None` survives the wire — the JSON has null."""
    res = McpResourceContent(text=None, mime_type=None)
    with patch.object(mcp_router, "mcp_read_resource", new=AsyncMock(return_value=res)):
        r = client.post(
            f"/v1/mcp/{SERVER_ID}/read",
            json=_server_body({"uri": "file:///x"}),
            headers=_auth(),
        )
    assert r.status_code == 200
    assert r.json()["result"] == {"text": None, "mimeType": None}


# --- helper: decode header ------------------------------------------


def test_decode_credential_header_base64_json() -> None:
    encoded = base64.b64encode(b'{"headers":{"X":"y"}}').decode()
    out = main_module._decode_mcp_credential_header(encoded)
    assert out == {"headers": {"X": "y"}}


def test_decode_credential_header_none() -> None:
    assert main_module._decode_mcp_credential_header(None) is None
    assert main_module._decode_mcp_credential_header("") is None


def test_decode_credential_header_garbage() -> None:
    assert main_module._decode_mcp_credential_header("not-base64-at-all!!!") is None


def test_decode_credential_header_non_object() -> None:
    encoded = base64.b64encode(b"[1, 2, 3]").decode()
    assert main_module._decode_mcp_credential_header(encoded) is None


# --- POST /v1/mcp/server (upsert) -----------------------------------


def _upsert_body(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Mirrors the in-Next route's body shape so the same payload
    targets either backend without marshalling."""
    base: dict[str, Any] = {
        "id": SERVER_ID,
        "workspaceId": "11111111-1111-1111-1111-111111111122",
        "name": "Cloud MCP",
        "url": "https://mcp.cloud/sse",
        "credentials": {"type": "header", "headers": {"X-API-Key": "secret"}},
        "enabled": True,
    }
    if extra:
        base.update(extra)
    return base


def test_mcp_server_upsert_rejects_missing_token(client: TestClient) -> None:
    r = client.post("/v1/mcp/server", json=_upsert_body())
    assert r.status_code == 401


def test_mcp_server_upsert_503_without_db_pool(client: TestClient) -> None:
    """No `SUPABASE_DB_URL` → no pool → can't impersonate the user for
    RLS. Surfaces as 503 (service misconfigured) rather than letting
    the RPC fail opaquely later."""
    r = client.post("/v1/mcp/server", json=_upsert_body(), headers=_auth())
    assert r.status_code == 503
    assert r.json()["code"] == "db_unconfigured"


def test_mcp_server_upsert_invalid_body_returns_422(client: TestClient) -> None:
    """Missing required field → FastAPI's auto-422. Confirms the
    pydantic schema actually validates."""
    bad = _upsert_body()
    del bad["name"]
    r = client.post("/v1/mcp/server", json=bad, headers=_auth())
    assert r.status_code == 422


def test_mcp_server_upsert_500_when_encryption_key_unset(
    client: TestClient,
) -> None:
    """`encryption_key_unset` → 500 (clear misconfig signal for
    monitoring). Mirrors the TS route's status mapping."""
    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=AsyncMock()),
        patch.object(
            mcp_router,
            "upsert_server_with_credentials",
            new=AsyncMock(return_value=UpsertResult(ok=False, error="encryption_key_unset")),
        ),
    ):
        r = client.post("/v1/mcp/server", json=_upsert_body(), headers=_auth())
    assert r.status_code == 500
    assert r.json()["code"] == "encryption_key_unset"


def test_mcp_server_upsert_502_on_other_rpc_failure(client: TestClient) -> None:
    """Any other RPC error → 502 with a generic `upsert_failed`
    code. The RPC's error message is forwarded for triage."""
    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=AsyncMock()),
        patch.object(
            mcp_router,
            "upsert_server_with_credentials",
            new=AsyncMock(return_value=UpsertResult(ok=False, error="row-level security violated")),
        ),
    ):
        r = client.post("/v1/mcp/server", json=_upsert_body(), headers=_auth())
    assert r.status_code == 502
    assert r.json()["code"] == "upsert_failed"
    assert "security" in r.json()["message"]


def test_mcp_server_upsert_maps_foreign_id_and_workspace(client: TestClient) -> None:
    """0039 SQLSTATEs map like the Next route: 23505 → 409, P0002 → 404."""
    for code, expected_status, expected_code in (
        ("23505", 409, "mcp_server_id_conflict"),
        ("P0002", 404, "workspace_not_found"),
    ):
        with (
            patch.object(mcp_router, "has_pool", return_value=True),
            patch.object(mcp_router, "get_pool", return_value=AsyncMock()),
            patch.object(
                mcp_router,
                "upsert_server_with_credentials",
                new=AsyncMock(return_value=UpsertResult(ok=False, error="x", code=code)),
            ),
        ):
            r = client.post("/v1/mcp/server", json=_upsert_body(), headers=_auth())
        assert r.status_code == expected_status
        assert r.json()["code"] == expected_code


def test_mcp_server_upsert_happy_path_calls_rpc_with_decoded_credential(
    client: TestClient,
) -> None:
    """The route hands the credentials dict (after dropping
    None-valued optional fields) verbatim to the upsert helper."""
    captured: dict[str, Any] = {}

    async def fake_upsert(
        _pool: Any,
        *,
        user_id: str,
        server_id: str,
        workspace_id: str,
        name: str,
        url: str,
        credentials: dict[str, Any],
        capabilities: dict[str, Any] | None = None,
        enabled: bool = True,
    ) -> UpsertResult:
        captured.update(
            user_id=user_id,
            server_id=server_id,
            workspace_id=workspace_id,
            name=name,
            url=url,
            credentials=credentials,
            capabilities=capabilities,
            enabled=enabled,
        )
        return UpsertResult(ok=True)

    with (
        patch.object(mcp_router, "has_pool", return_value=True),
        patch.object(mcp_router, "get_pool", return_value=AsyncMock()),
        patch.object(
            mcp_router,
            "upsert_server_with_credentials",
            new=fake_upsert,
        ),
    ):
        r = client.post("/v1/mcp/server", json=_upsert_body(), headers=_auth())
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    # JWT sub from `_auth()` is "00000000-0000-4000-8000-000000000001" by convention.
    assert captured["user_id"] == "00000000-0000-4000-8000-000000000001"
    assert captured["server_id"] == SERVER_ID
    assert captured["credentials"] == {
        "type": "header",
        "headers": {"X-API-Key": "secret"},
    }
    assert captured["enabled"] is True
