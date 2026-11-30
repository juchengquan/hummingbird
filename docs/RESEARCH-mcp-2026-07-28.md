# Research: agent-py's MCP client vs MCP spec revision 2026-07-28

Read 2026-11-30. Scope: `services/agent-py` MCP client (the browser never speaks MCP;
it goes through agent-py's `/v1/mcp/*` proxy, `apps/web/lib/client/api-client.ts:692-771`).

## Verdict

The two reported changes are real, but neither is what breaks us. 2026-07-28 does drop
protocol sessions (`Mcp-Session-Id`) and SSE resumability (`Last-Event-ID`, event ids).
Our client gets both from the `mcp` 1.27.2 SDK, which uses them only when the server
offers them, so their absence is harmless. The breaking change is a different one: the
same revision **removes the `initialize` handshake**. Every request must now carry its
protocol version in `_meta` and send the `MCP-Protocol-Version` / `Mcp-Method` /
`Mcp-Name` headers. Our client opens every operation with `initialize`
(`mcp_client.py:237`), so it is a **"legacy" client** in the spec's terms. The spec's own
compatibility matrix says legacy client + modern-only server = **fails** (HTTP 400). A
legacy client + "dual-era" server works, and so does a legacy client + 2025-era server.
The official SDKs' new servers are dual-era by default. I confirmed this with a real
`mcp` 2.3.0 server: discover, call and read all worked, both stateful and stateless. So
today nothing is broken for servers that are on 2025-era SDKs or have upgraded to them.
Only servers that ship 2026-07-28 *only* fail, and they fail fast (about 0.2 s) as a
generic `502 mcp_upstream_error`. That generic error hides the server's "supported
versions" message. The fix is to move to `mcp` 2.x, whose client negotiates both eras.
That move is a real migration, because the APIs we call were removed in 2.x.

## Changes vs 2025-11-25 and what our code does

Our code is the `mcp` SDK 1.27.2 (`uv.lock:1236-1237`; `pyproject.toml:24` says
`mcp>=1.27.2`, no upper bound), called from `mcp_client.py:199-238`. "SDK" lines below are
in `.venv/lib/python3.12/site-packages/mcp/`.

| Change in 2026-07-28 | Our code | Effect | Confidence |
|---|---|---|---|
| **`initialize` / `notifications/initialized` removed**; version + client capabilities go in each request's `_meta` (SEP-2575) | `session.initialize()` on every call (`mcp_client.py:237`); the SDK sends `initialize` with `protocolVersion: "2025-11-25"` (SDK `client/session.py:175`) | **Breaks against a modern-only server.** Spec matrix: "Legacy / Modern: Fails … rejected … with 400". Tested against a stub that follows the spec: `ExceptionGroup[HTTPStatusError 400]` in 0.2 s → proxy `502 mcp_upstream_error` (`routers/mcp.py:390-404`); local-MCP tool calls fail the same way. Works against dual-era and 2025-era servers | High (spec text + local test) |
| **Required request headers** `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` on every POST; a missing one → 400 `HeaderMismatch` -32020 (SEP-2243) | The SDK sends `mcp-protocol-version` only after `initialize`, and never sends `Mcp-Method`/`Mcp-Name` (SDK `client/streamable_http.py:148-163`) | Same failure as above: the first POST already fails validation. The stub logged our `initialize` POST with no `mcp-*` headers | High |
| **Protocol sessions removed** (`Mcp-Session-Id`, DELETE) (SEP-2567) | SDK stores a session id only if the response has one (`streamable_http.py:173-181`), sends it only if set (`:159-160`), DELETEs only if set (`:676-677`). We never set it: credentials can't name `mcp-session-id` (`mcp_client.py:268`) | **Tolerates absence.** Sessions were already optional in 2025-11-25 ("A server … MAY assign a session ID"). Tested: `mcp` 2.3.0 with `stateless_http=True` (no session id) → discover, call and read OK, no DELETE sent. We open a fresh session per operation anyway (`mcp_client.py:12-14`) | High |
| **SSE resumability removed** (`Last-Event-ID`, event ids); a broken stream loses the request, client MUST re-issue (SEP-2575) | We never ask to resume (no `resumption_token`). The SDK reconnects only after it has seen an event id (`streamable_http.py:404-435`, `:259-264`). `last-event-id` is denied as a credential header (`mcp_client.py:270`) | **Tolerates absence**: with no ids, nothing is resumed. Not relying on it. We don't re-issue a broken request either (the error becomes a 502 / tool error), which is acceptable for a per-call session | High |
| **GET stream endpoint removed** → `subscriptions/listen`; servers answer GET/DELETE with 405 | SDK opens the GET stream only when a session id exists (`streamable_http.py:259`) | Tolerates absence. Moot against modern-only servers, since `initialize` already failed | High |
| **`server/discover`** (MUST on servers) + `UnsupportedProtocolVersionError` (-32022, `data.supported`) | Not used; our `discover()` is `initialize` + `tools/list` / `resources/list` / `prompts/list` (`mcp_client.py:311-380`) | The 1.x SDK can't parse the error. The server's supported-versions text is dropped by our generic 502 | High |
| **Server-initiated requests → MRTR** (`InputRequiredResult`, `resultType` on all results) (SEP-2322) | We register no sampling / elicitation / roots callbacks; we read only `content`, `isError`, `contents` | No effect on 2025-era wire. Matters only after migrating (a 2.x client handles `resultType`) | Medium |
| `ping`, `logging/setLevel`, `roots/list_changed` removed; tasks moved to an extension | Not used | None | High |
| Resource-not-found code -32002 → -32602 | We don't branch on error codes | None | High |
| `x-mcp-header` → `Mcp-Param-*` headers clients MUST mirror | Not implemented (1.x SDK) | Only relevant to modern-era calls; part of the migration | Medium |

**Version negotiation today.** We send `protocolVersion: "2025-11-25"` (SDK 1.27.2
`LATEST_PROTOCOL_VERSION`, `types.py:27`). We accept `2024-11-05`, `2025-03-26`,
`2025-06-18` and `2025-11-25` (`shared/version.py:3`). If an `initialize` response names
any other version, for example `2026-07-28`, the SDK raises
`RuntimeError("Unsupported protocol version from the server: …")` (`client/session.py:190-191`),
and the proxy turns it into a 502. A spec-following dual-era server shouldn't do that: an
`initialize` selects legacy semantics, so it answers with a 2025-era version. In the
`mcp` 2.3.0 test, the server negotiated our version. The 1.x line never learned
2026-07-28: 1.30.0 (2026-09-07, the latest 1.x) still has `LATEST_PROTOCOL_VERSION =
"2025-11-25"`, and 1.x is now in maintenance only.

## Latent risk: the unbounded `mcp` pin

`mcp>=1.27.2` with no `<2` bound means `uv lock --upgrade` would resolve to 2.3.0.
CI and the Dockerfile use `uv sync --frozen`, so the lock protects us today.
2.x removes `streamablehttp_client` (ImportError), changes `httpx_client_factory`
(which must now return `httpx2` clients, so our guarded `httpx` factory,
`mcp_client.py:84-120`, doesn't fit) and removes
`get_server_capabilities()`. Our `_server_capabilities` (`mcp_client.py:455-478`) is
`hasattr`-guarded, so on 2.x it would silently return `{}` and discovery would list
nothing. The suite would catch an upgrade (`tests/fake_mcp_server.py` imports v1
`FastMCP`; tests patch `mcp.client.streamable_http.streamablehttp_client`), but only
because those names are gone.

## Sources (all read 2026-11-30)

- 2026-07-28 changelog (lists 2025-11-25 as the previous revision): https://modelcontextprotocol.io/specification/2026-07-28/changelog
- 2026-07-28 versioning and compatibility matrix: https://modelcontextprotocol.io/specification/2026-07-28/basic/lifecycle (renders as "Versioning and Compatibility")
- 2026-07-28 Streamable HTTP, incl. "Earlier Streamable HTTP Revisions" (405 on GET/DELETE, ignore `Mcp-Session-Id` / `Last-Event-ID`): https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
- 2025-11-25 transports (sessions MAY, resumability MAY): https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
- Python SDK releases: v2.0.0 (2026-07-28, "supports the 2026-07-28 revision and serves every earlier revision"), v1.28.0–v1.30.0: https://github.com/modelcontextprotocol/python-sdk/releases
- v2 migration guide (`streamablehttp_client` removed, `httpx2`, `get_server_capabilities` removed, `ClientSession.discover()`): https://github.com/modelcontextprotocol/python-sdk/blob/v2.0.0/docs/migration.md
- PyPI release history (1.29.0 / 2.0.0 on 2026-07-28; latest 2.3.0 on 2026-10-02): https://pypi.org/project/mcp/#history
- Local check: our `discover` / `call_tool` / `read_resource` (SDK 1.27.2) against `mcp` 2.3.0
  `MCPServer` (stateful and `stateless_http=True`): all OK. Against a modern-only stub
  that follows the spec (400 + -32020 to a headerless `initialize`): failed in 0.2 s.

## Recommended follow-ups

Decided in `PLAN-frontend-backend-split.md` Q175–Q176: 1 and 4 are done
(wave 18); 2 and 3 wait for `PLAN-mcp-sdk-v2.md`, written when the move
is picked up.

1. **Add `<2` to the pin now** (`mcp>=1.27.2,<2`). This is what the SDK's own release
   notes advise for projects that aren't ready, and it stops an accidental lock upgrade
   from breaking discovery quietly.
2. **Plan the move to `mcp` 2.x** so we can talk to modern-only servers. Use
   `ClientSession` + `discover()`, or the high-level `Client`, which "probes
   `server/discover` and falls back to the initialize handshake". Port the guarded
   transport to `httpx2` and pass a pre-built `http_client`, keeping IP pinning, no
   redirects and `trust_env=False`. Switch `_server_capabilities` to
   `session.server_capabilities`, and replace `tests/fake_mcp_server.py`'s `FastMCP`.
   Until then, modern-only servers are unsupported. Say so in
   `docs/PLAN-mcp-integration.md` and the user manual's MCP page.
3. **When migrating, extend `_DENIED_CREDENTIAL_HEADERS`** (`mcp_client.py:246-272`) with
   `mcp-method`, `mcp-name` and the `mcp-param-` prefix. These are transport-owned in
   2026-07-28, and a user credential mustn't be able to set them.
4. Optional, cheap: log the upstream HTTP status, or a "server requires MCP 2026-07-28"
   hint, on `mcp.proxy_failed`. The response body stays generic (the SSRF-oracle concern
   at `routers/mcp.py:398-400`), but an operator can then tell this failure from an
   outage.
