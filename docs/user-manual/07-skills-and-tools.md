<!-- pages-for: skill:webFetch, skill:webSearch, skill:imageGen, skill:searchFiles, panel:tools-tab, panel:skills-tab, panel:skills-dialog, slash:skills -->
<!-- related: apps/web/lib/shared/skills/registry.ts, apps/web/lib/shared/skills/, apps/web/components/panels/tools-tab.tsx, apps/web/components/panels/skills-tab.tsx, apps/web/components/panels/skills-dialog.tsx -->

# Tools & skills

## What it is
Two right-rail tabs decide how the AI works in a chat:

- **Tools** - *what the AI can do in this chat*: the built-in tools
  (web fetch, web search, image generation, file search, code
  interpreter) and the tools of the MCP servers connected to this
  workspace.
- **Skills** - *standing instructions the AI follows in this
  workspace*: short instructions you write (or paste as a SKILL.md).
  While a skill is on, its instructions are added to every chat in the
  workspace.

## How to open it
- Click **Tools** (wrench icon) or **Skills** (sparkles icon) in the
  right rail. On a phone, open the resources drawer from the chat
  header; it has the same tabs.
- The tool chips above the chat input open **Tools**.
- The paperclip's context menu has **Manage tools** and **Manage
  skills**.
- Type `/skills` to open the skills dialog (see
  [Slash commands](06-slash-commands.md)).

## Tools
- **Built-in** - each tool has an on/off switch for this chat. The pin
  next to it saves that on/off as the workspace default for new chats.
  The arrow opens a tool's settings (how many calls per turn, search
  providers, image aspect ratio, and so on). With no chat open, the switches
  edit the workspace defaults.
  - **Web fetch** (`/fetch`) - read a web page. No API key needed.
  - **Web search** (`/search`) - search the web with Tavily, Brave
    and/or Exa, whichever the deploy has keys for.
  - **Image generation** (`/image`) - make an image from a prompt (or
    a prompt and a reference image).
  - **File search** (`/files`) - pull more sections from your attached
    files when the inline view was cut short.
  - **Code interpreter** - run Python in a local sandbox, when the
    deploy has one.
- **Connected (MCP)** - each MCP server of this workspace, with its
  number of tools and an on/off switch. It's the same switch as in
  workspace settings: turning a server off there or here turns it off
  for every chat in the workspace, and the AI isn't offered its tools.
  **Manage connections…** opens workspace settings at the MCP section,
  where you add a server, its keys and its approval rules (see
  [MCP servers](24-mcp-server-config.md)).

## Skills
- Each skill has an on/off switch. A skill that's on adds its
  instructions to the system prompt of every chat in this workspace.
- **New skill…** opens the skill form: a name, a one-line description,
  a "when to use" hint and the instructions. **Paste a SKILL.md
  instead** fills the form from a SKILL.md file's text.
- Click a skill's name to edit or delete it.
- `/skills` opens the same skills in a dialog, where you can also copy
  a skill as SKILL.md or as a share link.

## Tips & gotchas
- Each built-in tool has a per-turn cap (in its settings) to stop
  runaway costs. The cap is shared across all enabled web providers
  in a single search.
- Some tools need sign-in. File search, for example, reads
  Supabase-stored full text via an RLS-scoped RPC.
- The tools on for this chat show as chips above the chat input. The ×
  on a chip pauses that tool for the next message only.
- A skill belongs to its workspace and is kept in this browser.
- The rail's counts show how many tools are on in this chat and how
  many skills are on in this workspace.

## Related
- [Slash commands](06-slash-commands.md)
- [MCP servers](24-mcp-server-config.md)
