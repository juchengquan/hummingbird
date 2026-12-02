import { describe, expect, test } from "bun:test"

import type { Conversation, Note } from "@/shared/types"

import { diffConversations, diffNotes } from "./handlers"

/** Migration 0053's columns through the browser's sync (right rail wave 2). */

const T = new Date("2026-12-01T00:00:00Z")

const note = (over: Partial<Note> = {}): Note => ({
  id: "n1",
  workspaceId: "ws",
  conversationId: "c1",
  messageId: "m1",
  body: "> x\n\nanswer",
  createdAt: T,
  updatedAt: T,
  ...over,
})

const conv = (over: Partial<Conversation> = {}): Conversation => ({
  id: "c1",
  workspaceId: "ws",
  title: "Chat",
  messages: [],
  createdAt: T,
  updatedAt: T,
  pinned: false,
  systemPrompt: "",
  selectedFileIds: [],
  ...over,
})

const row = (ops: ReturnType<typeof diffNotes>) => {
  expect(ops).toHaveLength(1)
  const [op] = ops
  if (op.kind !== "upsert") throw new Error("expected an upsert")
  return op.row
}

describe("notes.kind", () => {
  test("a plain note is written as 'note', an explained one as 'explained'", () => {
    expect(row(diffNotes([], [note()])).kind).toBe("note")
    expect(row(diffNotes([], [note({ kind: "explained" })])).kind).toBe("explained")
  })

  test("absent and 'note' are the same; a kind change is an upsert", () => {
    expect(diffNotes([note()], [note({ kind: "note" })])).toEqual([])
    expect(row(diffNotes([note()], [note({ kind: "explained" })])).kind).toBe("explained")
  })
})

describe("conversations.saved_item_ids / selected_saved_item_ids", () => {
  test("written with the header, empty when absent", () => {
    expect(row(diffConversations([], [conv()]))).toMatchObject({
      saved_item_ids: [],
      selected_saved_item_ids: [],
    })
    expect(
      row(diffConversations([], [conv({ savedItemIds: ["a", "n"], selectedSavedItemIds: ["n"] })])),
    ).toMatchObject({ saved_item_ids: ["a", "n"], selected_saved_item_ids: ["n"] })
  })

  test("Use in chat, an untick, a ×: each is an upsert", () => {
    const before = conv({ savedItemIds: ["n"], selectedSavedItemIds: ["n"] })
    expect(row(diffConversations([conv()], [before])).saved_item_ids).toEqual(["n"])
    expect(
      row(diffConversations([before], [conv({ savedItemIds: ["n"] })])).selected_saved_item_ids,
    ).toEqual([])
    expect(row(diffConversations([before], [conv()])).saved_item_ids).toEqual([])
  })
})
