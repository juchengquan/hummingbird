import { describe, expect, test } from "bun:test"

import { useStore } from "@/client/hooks/use-store"

/** The Saved tab's store paths (docs/PLAN-right-rail.md, wave 2). */

const conversation = (id: string) => useStore.getState().conversations.find((c) => c.id === id)

function chatWithAnswer() {
  const s = useStore.getState()
  const conv = s.createConversation()
  const msg = s.addMessage({ role: "assistant", content: "an answer" }, conv.id)
  return { conv, msg }
}

describe("Use in chat on the conversation", () => {
  test("add → ticked link; untick; × removes the link and leaves the item", () => {
    const { conv } = chatWithAnswer()
    const s = useStore.getState()
    const note = s.createNote({ conversationId: conv.id, body: "keep" })

    s.addSavedItemToChat(conv.id, note.id)
    expect(conversation(conv.id)?.savedItemIds).toEqual([note.id])
    expect(conversation(conv.id)?.selectedSavedItemIds).toEqual([note.id])

    useStore.getState().toggleSavedItemInChat(conv.id, note.id)
    expect(conversation(conv.id)?.savedItemIds).toEqual([note.id])
    expect(conversation(conv.id)?.selectedSavedItemIds).toBeUndefined()

    useStore.getState().removeSavedItemFromChat(conv.id, note.id)
    expect(conversation(conv.id)?.savedItemIds).toBeUndefined()
    expect(useStore.getState().notes.some((n) => n.id === note.id)).toBe(true)
  })

  test("another chat is not affected", () => {
    const a = chatWithAnswer().conv
    const b = chatWithAnswer().conv
    const note = useStore.getState().createNote({ conversationId: a.id, body: "x" })
    useStore.getState().addSavedItemToChat(a.id, note.id)
    expect(conversation(b.id)?.savedItemIds).toBeUndefined()
  })

  test("deleting the item drops it from every chat that used it", () => {
    const { conv } = chatWithAnswer()
    const s = useStore.getState()
    const note = s.createNote({ conversationId: conv.id, body: "n" })
    const art = s.createArtifact({ conversationId: conv.id, kind: "code", content: "x" })
    s.addSavedItemToChat(conv.id, note.id)
    useStore.getState().addSavedItemToChat(conv.id, art.id)

    useStore.getState().deleteArtifact(art.id)
    expect(conversation(conv.id)?.savedItemIds).toEqual([note.id])
    useStore.getState().deleteNote(note.id)
    expect(conversation(conv.id)?.savedItemIds).toBeUndefined()
    expect(conversation(conv.id)?.selectedSavedItemIds).toBeUndefined()
  })

  test("a branch keeps the links", () => {
    const { conv, msg } = chatWithAnswer()
    const note = useStore.getState().createNote({ conversationId: conv.id, body: "n" })
    useStore.getState().addSavedItemToChat(conv.id, note.id)
    const fork = useStore.getState().forkConversation(conv.id, msg.id)
    expect(fork && conversation(fork.id)?.savedItemIds).toEqual([note.id])
  })
})

describe("explained notes", () => {
  test("anchored to a message, not a bookmark of it", () => {
    const { conv, msg } = chatWithAnswer()
    useStore.getState().setActiveConversation(conv.id)
    const explained = useStore.getState().createNote({
      conversationId: conv.id,
      messageId: msg.id,
      body: "> x\n\nanswer",
      kind: "explained",
    })
    expect(explained.kind).toBe("explained")
    // Bookmarking the same message makes a bookmark beside it, and
    // un-bookmarking removes only that bookmark.
    const bookmark = useStore.getState().toggleMessageBookmark(conv.id, msg.id)
    expect(bookmark).not.toBeNull()
    expect(bookmark?.kind).toBeUndefined()
    expect(useStore.getState().toggleMessageBookmark(conv.id, msg.id)).toBeNull()
    expect(useStore.getState().notes.some((n) => n.id === explained.id)).toBe(true)
  })

  test("they outlive their chat (bookmarks don't)", () => {
    const { conv, msg } = chatWithAnswer()
    const explained = useStore.getState().createNote({
      conversationId: conv.id,
      messageId: msg.id,
      body: "answer",
      kind: "explained",
    })
    const bookmark = useStore.getState().toggleMessageBookmark(conv.id, msg.id)!
    useStore.getState().deleteConversation(conv.id)
    const notes = useStore.getState().notes
    expect(notes.some((n) => n.id === bookmark.id)).toBe(false)
    expect(notes.find((n) => n.id === explained.id)).toMatchObject({
      conversationId: null,
      messageId: null,
      kind: "explained",
    })
  })
})
