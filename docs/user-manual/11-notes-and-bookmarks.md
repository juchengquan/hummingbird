<!-- pages-for: panel:notes-tab, panel:pins-tab, panel:artifacts-tab -->
<!-- related: apps/web/components/panels/notes-tab.tsx, apps/web/components/panels/pins-tab.tsx, apps/web/components/panels/artifacts-tab.tsx, apps/web/components/panels/sources-tab.tsx -->

# Notes, pins & artifacts

## What it is
Three related surfaces for capturing outputs, all in the right rail
of the chat view. Saved web pages (once the **Links** tab) are now
sources the AI reads: see below.

## What you can do

### Notes (`Notes` tab)
Free-form notes scoped to a workspace. Use them for scratch work,
research digests, or any text you want kept alongside your chats.

### Pins (`Pins` tab)
Pinned explanations from the selection-driven **Explain** action
(Ctrl+E or the selection menu). Pins are per-conversation and vanish
on reload by design.

### Web pages (`Sources` tab)
Web pages - once called bookmarks, in the **Links** tab - now live in
the **Sources** tab with files and MCP resources. **Add web page**
fetches a URL's text into the workspace, and a ticked page is read by
the AI in that chat. See [Files & attachments](04-files-and-attachments.md).

### Artifacts (`Artifacts` tab)
Saved code or markdown snippets from assistant messages. Hover an
assistant message -> archive icon to save a snippet here.

## Tips & gotchas
- Pins are session-only - refreshing the page clears them. Save the
  valuable ones to Notes if you need them to survive a reload.
- Web pages are workspace-scoped. Move a workspace, move its web
  pages with it.
- Artifacts are conversation-scoped. Save the valuable ones to
  Notes to keep them across conversations.

## Related
- [Files & attachments](04-files-and-attachments.md)
- [Chat](02-chat.md)
- [Prompt library](10-prompt-library.md)
