<!-- pages-for: panel:saved-tab, panel:artifact-preview-dialog -->
<!-- related: apps/web/components/panels/saved-tab.tsx, apps/web/components/panels/artifact-preview-dialog.tsx, apps/web/components/panels/sources-tab.tsx, apps/web/lib/shared/saved-items.ts -->

# Saved: notes, explanations & artifacts

## What it is
The **Saved** tab on the right rail is your shelf of things kept from
chats. It says so at the top: *"Things you kept from chats. Use in
chat to give one to the AI."* It holds:

- **Artifacts** - code blocks, whole answers, extracted tables and
  summaries you saved from a message, and the images and files the AI
  made.
- **Notes** - free-form notes and message bookmarks.
- **Explained** - answers from the **Explain** popover that you
  pinned. Each keeps the passage you selected, the explanation and its
  web sources as links.

The AI does **not** read what's in Saved. To give an item to the AI,
press **Use in chat** (below). Saved used to be three tabs (Notes,
Artifacts and Pins); a browser that was on one of them opens on Saved.

## How to open it
- Click the **Saved** (star) icon on the right rail in the chat view.
  On a phone, open the resources drawer from the chat header and pick
  **Saved**.
- The toast after you save something (an artifact, a table, a
  bookmark, a pinned explanation) has an **Open** button that shows it
  in Saved.
- In the chat input's paperclip (**Attach context**) menu, **Browse
  saved**.

## What you can do
- **One list, newest first.** Everything saved in the workspace, from
  every chat. A pinned artifact stays on top.
- **Filters:** **All**, **Code & docs** (artifacts), **Notes** and
  **Explained**, each with its count. **Search saved** matches titles
  and text.
- **This chat** narrows the list to what came from the chat that's
  open.
- **from *chat*:** each item says which chat it came from. Click it to
  open that chat, at the message when the item is anchored to one.
- **Artifacts:** click one to open it. From there: rename, **Version
  history** (restore an earlier version), **Preview** a live HTML
  artifact, **Send to editor**, **Copy**, **Pin** / **Unpin** and
  **Delete**.
- **Notes:** **New note** adds one (it records the open chat as its
  source). Type in a note to edit it; it saves as you type. A bookmark
  (the bookmark icon on an assistant message) shows the message it
  marks.
- **Explained:** click one to expand it to the full answer and its
  sources. The pencil edits it like any note.
- **Send to editor** (the paper-plane icon) appends a note to the open
  document; **Delete** asks first.

### Pin an explanation
Select text in an answer, pick **Explain**, then **Pin** (or
`Cmd+Enter` / `Ctrl+Enter`) in the popover. The answer is saved as an
**Explained** note, anchored to the message it explains. It's kept
and synced like any note, so it's still there after a reload.

### Use in chat
**Use in chat** gives a saved item to the AI in **this chat only**.
It's offered on notes (explanations too) and on code, markdown, JSON
and table artifacts; images and files don't have it yet.

- The item appears in this chat's **Sources** tab, labelled **from
  Saved**, already ticked.
- It's a live link: every message you send takes the item's **latest**
  version, so an edit to the note or a new artifact version goes with
  your next message.
- Untick it in Sources to pause it, or press its **x** to stop using
  it in this chat. Neither touches the saved item itself.
- Other chats aren't affected. Press **In this chat** on the item in
  Saved to stop using it here too.

### Web pages
Web pages (once the **Links** tab) are sources the AI reads, in the
**Sources** tab with files and MCP resources. See [Files &
attachments](04-files-and-attachments.md).

## Tips & gotchas
- Saved is per workspace. Items stay when their chat is deleted (the
  "from" line then says *from a deleted chat*); bookmarks go with
  their chat, since the message they mark is gone.
- Deleting a saved item also removes it from every chat that used it.
- Signed in, Saved syncs across your devices, Use in chat included. A
  server that hasn't applied migration `0053_saved_items.sql` still
  syncs notes and chats, but the "explained" kind and Use in chat
  links stay on the device that made them.
- The artifact tick of the old Artifacts tab was never sent to the AI.
  It's gone, and nothing you ticked there is sent now: use **Use in
  chat** instead.

## Related
- [Files & attachments](04-files-and-attachments.md)
- [Chat](02-chat.md)
- [Library](14-library.md)
- [Prompt library](10-prompt-library.md)
