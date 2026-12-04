<!-- pages-for: panel:chat, panel:chat-header, slash:new, slash:clear, slash:rename, slash:model, slash:help, slash:personas -->
<!-- related: apps/web/components/panels/chat.tsx, apps/web/components/panels/chat-header.tsx, apps/web/lib/shared/run-agents.ts, apps/web/lib/shared/commands/registry.ts, apps/web/lib/shared/skills/registry.ts -->

# Chat

## What it is
The main conversation surface. You send messages; the model streams a
reply. Attachments, slash commands, and skills are all available from
the chat input.

## How to open it
Click any conversation in the **Chats** section of the left sidebar,
or click the **+** next to the **Chats** group to start a new one.

## What you can do
- Type a message and press **Enter** to send. **Shift+Enter** inserts
  a newline without sending.
- Drag a file onto the input to attach it to the conversation.
- Use `/` to open the slash-command menu: type `/` and pick from the
  list, or keep typing to filter.
- Use `#` to mention a file, bookmark, or other resource from your
  workspace. The mention is auto-attached to the message.
- Hover an assistant message to see the **archive** and **bookmark**
  actions. What you save lands in the right rail's **Saved** tab
  ([Saved](11-notes-and-bookmarks.md)).
- Switch the model on the fly with `/model <name>`. With no name it
  opens the picker.
- Select text in a message and pick **Explain** (or `Ctrl+E`) for a
  short explanation in a popover. It uses the conversation so far, the
  chat model and the workspace prompt. It is a throwaway run: it uses no tools (no web search, no questions), it is
  not saved to the conversation or your tasks, and closing the popover
  stops it. To keep an explanation, **Pin** it: it's saved as an
  **Explained** note in Saved ([Saved](11-notes-and-bookmarks.md)).

## The chat header
The bar above the messages shows where you are (workspace → chat, click
the title to rename) and the controls for the next message:

- **Model** - the model that answers. It lists only the models the
  deploy can run ([Model providers](23-model-providers.md)); a chat
  whose model isn't available is switched to the default, with a note.
- **Agent** - which agent runs the chat's turns. It appears only when the
  selected model offers more than one agent on this deploy: **Native**
  (the usual assistant - the app's own agent loop - always there), and -
  where the deploy enables them - **Deep Agents (LangChain)** (LangChain
  deepagents: the same tools, approvals and questions as Native, on a
  different agent loop) and **Claude Agent SDK** (the same tools,
  approvals and questions as Native, run by Claude Code); both are
  trials. Deep Agents may plan the work as a to-do list (not shown in the
  chat yet) and hand parts to a helper sub-agent: a **task** pill, with
  the helper's own tool calls next to it; its approvals and questions
  come to you as usual. An agent the app has no name for shows its id. A
  server runs only a few Claude Agent SDK chats at once; when it is busy
  the reply says so - retry in a moment. The choice is saved per chat (a
  new chat starts on Native; a branch keeps its source's agent). Native
  was called Standard before; chats saved on it open on Native. If you
  switch to a model that doesn't offer the chat's agent, or the deploy
  stops offering it, the chat runs on Native meanwhile and says so; it
  keeps its choice, which comes back when the model offers that agent
  again. Agents other than Native answer chat messages only: a message
  sent as a **Task** always runs on Native, so the menu is hidden in Task
  mode. If the server refuses the agent anyway, the reply shows **Agent
  not available** - pick Native and retry.
- **Reasoning effort** - for models that think before answering.
- **Task** - send the next message as a long-running task
  ([Agent tasks](08-agent-tasks.md)); shown when you are signed in.

## Tips & gotchas
- Streaming tokens render as they arrive - long replies can be
  cancelled by hitting Esc or sending another message.
- The reasoning panel (when present) is collapsible. Reasoning tokens
  are not shown by default on all models.
- Some skills (web search, image generation) require their own API
  keys in the agent service's env (`services/agent-py/.env`). If a
  skill toggle is greyed out, ask the self-hoster to enable the key.
- A persona that limits its MCP servers (`/personas`) limits them in
  its replies and tasks: only the
  servers it allows offer tools, and one that allows none uses no MCP
  tools at all. Local-mode servers count too: tick them in the persona
  to use them in chat (tasks can't use local-mode servers).
- A message sent as a persona stays that persona's: Regenerate, Edit,
  Retry and answering one of its cards use the persona's current
  prompt, model and skills, and never more MCP servers than it allowed
  when the message was sent. That limit holds if the persona is deleted.
- Chat runs on the deploy's agent service (agent-py); there is no
  backend to pick any more - see [Settings & theme](12-settings-and-theme.md).
- **Questions from the assistant.** When the
  assistant needs you mid-answer - approve a tool call, pick an option,
  type an answer, or fill in an interactive card (confirm, form, date
  picker) - the reply pauses and answer cards appear under it, the same
  cards the [task strip](08-agent-tasks.md) uses. Answer them and the
  same reply continues: the cards go away as soon as the assistant picks
  your answer up, and an interactive card you answered stays in the reply
  showing what you picked (also after a reload). With several questions,
  the answers are sent together once all are answered (**Change** edits
  one before that).
  Sending a new message instead skips the question. The cards survive a
  reload. A question that has expired can only be dismissed; if the
  answer comes too late for the server, **Resend message** asks again
  from your original message. If another tab or device already answered,
  the card says so and can be dismissed.

## Related
- [Slash commands](06-slash-commands.md)
- [Files & attachments](04-files-and-attachments.md)
- [Settings & theme](12-settings-and-theme.md)
