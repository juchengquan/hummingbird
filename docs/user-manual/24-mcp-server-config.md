<!-- pages-for: panel:workspace-mcp-section -->
<!-- related: services/agent-py/src/agent_py/routers/mcp.py, apps/web/lib/client/hooks/store/slices/mcp.ts, apps/web/components/panels/workspace-mcp-section.tsx, apps/web/components/panels/sources-tab.tsx, apps/web/components/panels/tools-tab.tsx -->

# MCP server config

## What it is
The Model Context Protocol (MCP) lets Hummingbird call tools
exposed by external servers over HTTP. Servers belong to a
workspace and are set up in workspace settings, in the **MCP** section. Resources a
server exposes are added to a chat from the right rail's **Sources**
tab (**Add from MCP...**, then tick them - see
[Files & attachments](04-files-and-attachments.md)).

The right rail's **Tools** tab lists the workspace's servers under
**Connected (MCP)**, each with its number of tools and an on/off
switch. It's the same switch as the one in workspace settings: a server
that's off is off for every chat in the workspace, and the AI isn't
offered its tools. **Manage connections...** there opens workspace
settings at the MCP section (see [Tools & skills](07-skills-and-tools.md)).

## Adding a server

1. Open workspace settings and go to the **MCP** section (or press
   **Manage connections...** in the Tools tab).
2. Click **+ Add**.
3. Fill in the server's **Name** and **URL** (an HTTP endpoint, e.g.
   `https://mcp.example.com/mcp`).
4. Pick where the credential is kept: **Local** (this device only) or
   **Cloud** (synced across devices; needs sign-in).
5. Pick the **Authentication**: **Bearer token** (paste it) or **None**.
   Cloud mode needs a token.
6. Optionally tick **Require approval for all tools from this server**.
7. Click **Add server**. Hummingbird connects and lists the server's
   tools and resources; the refresh button on its row runs that again.

## Local vs cloud credentials

Both kinds of server belong to the workspace, and the server itself
(name, URL, switch) syncs like the rest of the workspace when you're
signed in. They differ in where the **credential** is kept:

| | Local | Cloud |
|---|---|---|
| Where the credential is kept | This browser only | Encrypted in Postgres (`MCP_ENCRYPTION_KEY`) |
| On another device | The server shows up, but its token must be entered again there | Works as is |
| Needs sign-in | No | Yes |
| Needs `MCP_ENCRYPTION_KEY` on the deploy | No | Yes |

Only HTTP servers are supported; there is no stdio (command) transport.

## Tips & gotchas
- The MCP panel's discovery, resource reads and tool calls go through
  the deploy's agent service (agent-py). When the deploy has accounts
  (Supabase configured) they need sign-in ("Sign in required"
  otherwise); a deploy without accounts serves them anonymously, up to
  120 calls per minute per IP. Cloud-mode servers always need sign-in.
- Rotating `MCP_ENCRYPTION_KEY` invalidates every existing
  cloud-mode credential. Users have to re-add their servers.
- If a tool call returns a "permission denied" error from a
  cloud-mode server, the encryption key may have been rotated.
- The MCP server list is per workspace: a server added in one
  workspace isn't offered in another. Add it again there if needed.
- Servers that speak **only** the newest MCP revision (2026-07-28) are
  not supported yet. Discovery fails with a generic "upstream error".
  Servers on earlier revisions, or ones that accept both (the official
  SDKs' servers do by default), work. The deploy's agent-py log line
  `mcp.proxy_failed` shows `upstream_status: 400` with a hint when this
  is the likely cause.

## Related
- [Tools & skills](07-skills-and-tools.md)
- [Environment variables](21-environment-variables.md)
- [Encryption keys](25-encryption-keys.md)
- [Troubleshooting](26-troubleshooting.md)
