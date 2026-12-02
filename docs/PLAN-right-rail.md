# Plan: the right sidebar

Status: **Done.** Wave 1 #324, wave 2 #326, wave 3 #325. Decided in a
design interview on 2026-12-02 (R1–R10 below); R10 and the items under
"Later" are still open.

## Goal

The right sidebar (`apps/web/components/sidebars/resources.tsx`) has
eight tabs today: Files, Links, Notes, Artifacts, Pins, MCP, Skills,
and Tasks in project workspaces. Several of them do the same job under
different names, and some don't do what they look like they do:

- **Ticks.** The artifact tick looks like "attached", but it is never
  sent to the model.
- **Skills.** The Skills tab holds tool switches, while the real skills
  (SKILL.md) are reachable only by typing `/skills`.
- **Pins.** Pins vanish on reload.

Regroup the tabs by **what you do there**, each with one job:

```
 ┌──┐
 │▦ │ Tasks    (project workspaces only)  plan the work; Run as task
 │⇲ │ Sources  "Ticked items are read by the AI in this chat."
 │★ │ Saved    "Things you kept from chats. Use in chat to give one to the AI."
 │⚒ │ Tools    what the AI can do: built-in tools + connected MCP servers
 │✦ │ Skills   standing instructions you wrote (SKILL.md)
 └──┘
```

| New tab | Made from today's | The one question it answers |
|---|---|---|
| **Sources** | Files + Links + MCP resources | what does the AI read in this chat? |
| **Saved** | Artifacts + Notes + Pins | what did I keep from my chats? |
| **Tools** | Skills tab (tool switches) + MCP server switches | what can the AI do? |
| **Skills** | the `/skills` dialog | what standing advice does the AI follow? |
| **Tasks** | Tasks (unchanged) | what's the plan for this project? |

Your data doesn't move: these are the same store slices and tables,
grouped differently on screen. The exceptions are the rail's saved
tab id (D4), one notes column (R8) and the dead tick's field (R1).

## Decisions

| # | Decision |
|---|---|
| R1 | Two tabs split by **"does the AI read it?"**. **Sources:** add things (upload a file, add a web page, MCP resources) and tick what the AI reads in this chat. **Saved:** your shelf of things kept from chats. Open, edit, send to the editor, jump to the message; the AI doesn't read these. A saved item has a **Use in chat** button that puts it in Sources. The artifact tick (`Conversation.selectedArtifactIds`), which looks attached but is never sent, goes |
| R2 | The **Tasks** board stays a right-sidebar tab, project workspaces only, first in the rail. Unchanged |
| R3 | Today's Skills tab becomes **Tools**: the 5 built-in tools (web search, web fetch, image generation, file search, code interpreter) with their switches and settings, and the workspace's connected **MCP servers**, each with an on/off switch. These are the same switches as in workspace settings, not separate ones. **Manage connections…** opens the settings section, where adding a server, keys and approval rules stay. Per-chat on/off for single MCP tools may come later |
| R4 | The SKILL.md skills get their own **Skills** tab, for now separate from Tools. It lists skills with on/off switches and has **New skill…**, which opens today's `SkillsDialog`. `/skills` keeps working |
| R5 | **Skills over MCP** (draft SEP-2640, `io.modelcontextprotocol/skills`) comes later: after the proposal is final, and after the MCP SDK 2.x upgrade. The Skills tab leaves room for a server's skills, labelled "from <server>" |
| R6 | Names are **Sources** and **Saved**. Each tab opens with a one-line explanation (the quotes in the sketch above). The others are **Tools**, **Skills** and **Tasks** |
| R7 | **Use in chat** is a **live link, this chat only**. The item appears in this chat's Sources, already ticked, labelled "from Saved". Each turn sends its **latest** version as an `inlineFile` attachment (an existing `RunAttachment` kind, so no contract or backend change). Unticking or removing it leaves the saved item alone. Other chats aren't affected |
| R8 | Pinning an explanation **saves it as a note** of kind "Explained": the answer plus its web sources as links, anchored to its message (`Note.messageId`). It's kept, synced and editable like any note. The session-only `pinnedExplanations` slice and the Pins tab go |
| R9 | **Saved** shows the **whole workspace**, newest first. Each item shows the chat it came from ("from *Q3 plan*"), which jumps there. A **This chat** switch narrows it to the current conversation. Filters are All / Code & docs / Notes / Explained |
| R10 | The left sidebar's **Library** panel (`components/panels/library.tsx`), a workspace-wide index of artifacts and generated images, overlaps with Saved. **Left alone for now**; decided after Saved ships, by whether Library is still used |

**Defaults** (assumed in the interview, not asked):

| # | Default |
|---|---|
| D1 | Sources lists workspace items and this chat's private items together. A private one carries a small "this chat" label, the two lanes `context-sources.ts` already has |
| D2 | The phone drawer (`resources-mobile-drawer.tsx`) gets the same tabs |
| D3 | The workspaces screen keeps its files-only rail (`mode="workspaces"`), named Sources |
| D4 | The persisted `resourcesSidebarTab` is mapped by a store migration: `files` / `links` / `mcp` → `sources`; `notes` / `artifacts` / `pins` → `saved`; `skills` → `tools` (that tab held the tool switches); `project` stays |
| D5 | **Use in chat** is offered on text items (code, markdown, JSON and table artifacts, notes) first; image and file artifacts later |

## Waves

Each wave is one PR to `dev`, with the usual gates: `bun run check`,
`bun run test`, `bun run test:e2e`, and `bun run docs:user-manual:build`
plus its check. A wave that touches SQL also runs `bun run test:db`.

### Wave 1: Sources (R1, R6, D1–D4)

- A new `sources-tab.tsx`: Files (`ChatResourcesPanel`), Links and MCP
  resources (`mcp-tab.tsx`) in one list.
  - Each row carries a kind label (file / web page / MCP resource) and a
    "this chat" label where it applies.
  - Buttons: **Upload file**, **Add web page**, **Add from MCP…**.
  - Ticks keep their current fields (`selectedMcpResourceIds`,
    `selectedUrlBookmarkIds`, the file selection).
- The rail: Sources replaces Files, Links and MCP.
  - The tab id migration (D4), with a store version bump.
  - The phone drawer (D2) and the workspaces-mode rail (D3).
- **Tests:** a ticked file, web page and MCP resource each go with the
  turn (the existing attachment specs, retargeted); the tab migration
  (`persist.test.ts`).
- **Manual:** `04-files-and-attachments.md`, `11-notes-and-bookmarks.md`
  (Links).

### Wave 2: Saved (R1, R7, R8, R9, D5)

- A new `saved-tab.tsx`: artifacts and notes in one list, newest first.
  - Filters All / Code & docs / Notes / Explained, plus the **This
    chat** switch.
  - "from <chat>" jumps to the chat; open, edit, send to the editor as
    today.
- **Explained notes (R8):**
  - `notes.kind` (`'note'` | `'explained'`, default `'note'`) in
    migration **0053**, with the sync mapping and `Note.kind`.
  - **Pin** in the Explain popover creates an `explained` note.
  - Remove the `pinnedExplanations` slice and `pins-tab.tsx`.
- **Use in chat (R7):**
  - A conversation field lists the saved items in use (artifact and note
    ids), synced like the other `selected*` fields.
  - `lib/client/runs/attachments.ts` sends each item's latest text as an
    `inlineFile`.
  - Sources shows each item as a ticked "from Saved" row.
- **The dead tick (R1):**
  - The store migration clears `selectedArtifactIds`, so nothing ticked
    under the old tick starts being sent.
  - Drop the field and its `snapshot-merge.ts` entry.
- **Tests:**
  - Use in chat sends the latest version, after an edit too, in this
    chat only.
  - An explanation pinned, then reloaded, is still there.
  - `test:db` for 0053.
- **Manual:** `11-notes-and-bookmarks.md`.

### Wave 3: Tools and Skills (R3, R4, R5)

- **Tools:** today's `skills-tab.tsx` (renamed `tools-tab.tsx`) plus an
  MCP servers section.
  - Each server shows its name and tool count, with `server.enabled`'s
    switch, as in `workspace-mcp-section.tsx`.
  - **Manage connections…** opens workspace settings at the MCP section.
- **Skills:** a new `skills-tab.tsx` lists the workspace's user skills,
  with on/off switches (`setUserSkillEnabled`) and **New skill…**
  (`SkillsDialog`). `/skills` is unchanged.
- **Tests:**
  - An MCP switch in Tools and the one in settings stay in step.
  - A skill switched off in the tab leaves the system prompt.
- **Manual:** `07-skills-and-tools.md`.

## Later

- Per-chat on/off for single MCP tools (R3); this needs agent-py work.
- Skills over MCP (R5), after SEP-2640 is final and the MCP SDK 2.x
  upgrade.
- **Use in chat** for image and file artifacts (D5).
- Merging Skills into Tools (R4, "for now").
- Keep or drop the Library panel (R10), after wave 2.
