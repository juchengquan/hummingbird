<!-- pages-for: panel:sources, panel:sources-tab, panel:add-web-page-dialog, panel:mcp-resource-picker-dialog -->
<!-- related: apps/web/components/panels/sources-tab.tsx, apps/web/components/panels/sources.tsx, apps/web/lib/client/file-utils.tsx, services/agent-py/src/agent_py/routers/extract.py -->

# Files & attachments

## What it is
Everything the AI can read in a chat lives in one place: the
**Sources** tab on the right rail. It holds three kinds of source:

- **Files** you upload (PDF, Word, Excel, images, code, plain text).
- **Web pages** - a URL the server fetched, kept as text.
- **MCP resources** - documents exposed by a connected MCP server.

The tab has one job, and says so at the top: *"Ticked items are read
by the AI in this chat."* Workspace sources are shared by every chat
in the workspace, and each chat ticks the ones it wants. A source
that belongs to one chat only carries a small **this chat** label.

## How to open it
- Click the **Sources** icon on the right rail in the chat view. On a
  phone, open the resources drawer from the chat header; Sources is
  its first tab (after **Tasks** in a project workspace).
- In the chat input, open the paperclip (**Attach context**) menu and
  pick **Browse sources**, **Add web page** or **Add MCP resource**.
- On the workspaces screen the right rail's **Sources** tab manages
  the workspace's file library instead (no ticks, with delete).
- **Manage workspace files ->** at the bottom of the tab opens the
  full file view.

## What you can do
- **Upload file** - add files to the workspace. They arrive ticked
  for the current chat. You can also drag a file onto the chat input
  or use the input's **+** button: those files belong to this chat
  only.
- **Add web page** - paste a URL; the server fetches the page and
  extracts up to 200 KB of text. It arrives ticked. Hover a page to
  preview it, re-fetch it, or remove it.
- **Add from MCP...** - pick a resource discovered on one of the
  workspace's MCP servers (configure servers in workspace settings
  first). Tick it to have the AI read it.
- **Tick or untick** any workspace source to choose whether the AI
  reads it in this chat. The count at the top shows how many are
  ticked. Each row says what it is: *file*, *web page* or *MCP
  resource*.
- Sources labelled **this chat** are always read in that chat; their
  **x** removes them from the chat.
- Sources labelled **from Saved** are notes and artifacts you gave
  this chat with **Use in chat** in the Saved tab. Each message sends
  the item's latest version. Untick one to pause it; its **x** stops
  using it in this chat and leaves the saved item alone. See
  [Saved](11-notes-and-bookmarks.md).
- Search all sources by name, title, URL or server from the search
  box.
- Hover a file to preview it (PDF, image, Word, CSV, text). Each file
  shows its text-extraction status.
- In the paperclip menu, switch an attached file between **inline**
  (full content in the prompt) and **RAG** (the model pulls from the
  full text on demand).

## Tips & gotchas
- Large PDFs and code repositories can take a few seconds to extract
  the first time. The extraction status badge on each row shows
  progress.
- `searchFiles` (the `/files` skill) requires sign-in - full text is
  stored in Supabase. Without it, only inline content is available to
  the model.
- Web pages only reach public hosts: private URLs and IP addresses are
  refused. A page is read as it was when last fetched - re-fetch it to
  update it.
- Deleting a file (from the workspaces screen or the full file view)
  removes it from the workspace and from any conversation that
  referenced it. This is permanent.

## Related
- [Saved: notes, explanations & artifacts](11-notes-and-bookmarks.md) - **Use in chat** adds a saved item to Sources
- [MCP server config](24-mcp-server-config.md)
- [Skills & tools](07-skills-and-tools.md)
- [Chat](02-chat.md)
