import { describe, expect, test } from "bun:test"

import type { Artifact, Conversation, Note } from "./types"
import {
  addSavedLink,
  canUseInChat,
  explainedNoteBody,
  linkedSavedItems,
  noteTitle,
  parseExplainedNote,
  pruneSavedLinks,
  removeSavedLink,
  savedFilterCounts,
  savedItemFileName,
  savedItemsToSend,
  savedList,
  toggleSavedLinkTick,
  type SavedItem,
} from "./saved-items"

const at = (minute: number) => new Date(Date.UTC(2026, 0, 1, 0, minute))

const artifact = (id: string, over: Partial<Artifact> = {}): Artifact => ({
  id,
  workspaceId: "w",
  conversationId: "c1",
  messageId: null,
  kind: "code",
  language: "ts",
  title: id,
  content: `content of ${id}`,
  storagePath: null,
  pinned: false,
  createdAt: at(0),
  ...over,
})

const note = (id: string, over: Partial<Note> = {}): Note => ({
  id,
  workspaceId: "w",
  conversationId: "c1",
  messageId: null,
  body: `body of ${id}`,
  createdAt: at(0),
  updatedAt: at(0),
  ...over,
})

const conv = (over: Partial<Conversation> = {}): Conversation => ({
  id: "c1",
  workspaceId: "w",
  title: "Chat",
  messages: [],
  createdAt: at(0),
  updatedAt: at(0),
  pinned: false,
  systemPrompt: "",
  selectedFileIds: [],
  ...over,
})

const ids = (items: SavedItem[]) => items.map((i) => i.id)

describe("savedList (R9)", () => {
  const artifacts = [
    artifact("a-old", { createdAt: at(1) }),
    artifact("a-new", { createdAt: at(5), conversationId: "c2" }),
    artifact("img", { kind: "image", createdAt: at(3) }),
  ]
  const notes = [
    note("n", { createdAt: at(4) }),
    note("x", { kind: "explained", createdAt: at(2), conversationId: "c2" }),
    note("orphan", { conversationId: null, createdAt: at(6) }),
  ]

  test("artifacts and notes in one list, newest first", () => {
    expect(ids(savedList({ artifacts, notes }))).toEqual(["orphan", "a-new", "n", "img", "x", "a-old"])
  })

  test("a pinned artifact stays on top", () => {
    const pinned = artifacts.map((a) => (a.id === "a-old" ? { ...a, pinned: true } : a))
    expect(ids(savedList({ artifacts: pinned, notes }))[0]).toBe("a-old")
  })

  test("filters: Code & docs = artifacts, Notes = plain notes, Explained = explained notes", () => {
    expect(ids(savedList({ artifacts, notes, filter: "docs" }))).toEqual(["a-new", "img", "a-old"])
    expect(ids(savedList({ artifacts, notes, filter: "notes" }))).toEqual(["orphan", "n"])
    expect(ids(savedList({ artifacts, notes, filter: "explained" }))).toEqual(["x"])
  })

  test("This chat narrows to the conversation's items, under any filter", () => {
    expect(ids(savedList({ artifacts, notes, conversationId: "c2" }))).toEqual(["a-new", "x"])
    expect(ids(savedList({ artifacts, notes, conversationId: "c2", filter: "notes" }))).toEqual([])
    expect(ids(savedList({ artifacts, notes, conversationId: "c1", filter: "docs" }))).toEqual(["img", "a-old"])
  })

  test("a search matches a title or the text", () => {
    expect(ids(savedList({ artifacts, notes, query: "BODY OF N" }))).toEqual(["n"])
    expect(ids(savedList({ artifacts, notes, query: "a-new" }))).toEqual(["a-new"])
  })

  test("filter counts follow This chat", () => {
    expect(savedFilterCounts({ artifacts, notes })).toEqual({ all: 6, docs: 3, notes: 2, explained: 1 })
    expect(savedFilterCounts({ artifacts, notes, conversationId: "c2" })).toEqual({
      all: 2,
      docs: 1,
      notes: 0,
      explained: 1,
    })
  })
})

describe("Use in chat links (R7)", () => {
  test("added ticked; untick keeps the row; × drops it; the item is untouched", () => {
    let c = addSavedLink(conv(), "n1")
    expect(c.savedItemIds).toEqual(["n1"])
    expect(c.selectedSavedItemIds).toEqual(["n1"])
    expect(addSavedLink(c, "n1")).toBe(c)

    c = toggleSavedLinkTick(c, "n1")
    expect(c.savedItemIds).toEqual(["n1"])
    expect(c.selectedSavedItemIds).toBeUndefined()
    c = toggleSavedLinkTick(c, "n1")
    expect(c.selectedSavedItemIds).toEqual(["n1"])

    c = removeSavedLink(c, "n1")
    expect(c.savedItemIds).toBeUndefined()
    expect(c.selectedSavedItemIds).toBeUndefined()
  })

  test("ticking an id the chat doesn't hold does nothing", () => {
    const c = conv()
    expect(toggleSavedLinkTick(c, "n1")).toBe(c)
  })

  test("prune drops gone ids and keeps identity when nothing changed", () => {
    const c = conv({ savedItemIds: ["a", "b"], selectedSavedItemIds: ["a", "b"] })
    expect(pruneSavedLinks(c, () => true)).toBe(c)
    const pruned = pruneSavedLinks(c, (id) => id !== "a")
    expect(pruned.savedItemIds).toEqual(["b"])
    expect(pruned.selectedSavedItemIds).toEqual(["b"])
  })

  test("what a turn sends: linked, ticked, known, text — in the order they were added", () => {
    const slices = {
      artifacts: [artifact("code"), artifact("img", { kind: "image" }), artifact("file", { kind: "file" })],
      notes: [note("n1"), note("n2", { kind: "explained" })],
    }
    const c = conv({
      savedItemIds: ["n2", "code", "img", "file", "gone", "n1"],
      selectedSavedItemIds: ["n2", "code", "img", "file", "gone"],
    })
    expect(linkedSavedItems(c, slices).map((l) => [l.item.id, l.ticked])).toEqual([
      ["n2", true],
      ["code", true],
      ["n1", false],
    ])
    expect(ids(savedItemsToSend(c, slices))).toEqual(["n2", "code"])
    expect(savedItemsToSend(null, slices)).toEqual([])
  })

  test("Use in chat is offered on notes and text artifacts only (D5)", () => {
    for (const kind of ["code", "markdown", "json", "table"] as const) {
      expect(canUseInChat({ type: "artifact", id: "a", row: artifact("a", { kind }) })).toBe(true)
    }
    for (const kind of ["image", "file", "other"] as const) {
      expect(canUseInChat({ type: "artifact", id: "a", row: artifact("a", { kind }) })).toBe(false)
    }
    expect(canUseInChat({ type: "note", id: "n", row: note("n", { kind: "explained" }) })).toBe(true)
  })

  test("file names by kind", () => {
    const name = (row: Artifact) => savedItemFileName({ type: "artifact", id: row.id, row })
    expect(name(artifact("a", { title: "Parser", language: "python" }))).toBe("Parser.py")
    expect(name(artifact("a", { title: "Data", kind: "json", language: null }))).toBe("Data.json")
    expect(name(artifact("a", { title: "Plan.md", kind: "markdown", language: null }))).toBe("Plan.md")
    expect(savedItemFileName({ type: "note", id: "n", row: note("n", { body: "# Q3 plan\nmore" }) })).toBe(
      "Q3 plan.md",
    )
  })
})

describe("explained notes (R8)", () => {
  const body = explainedNoteBody({
    selection: "the halting problem\nis undecidable",
    content: "It means no program can decide [1].",
    results: [
      { title: "Halting [problem]", url: "https://en.wikipedia.org/wiki/Halting_problem" },
      { title: "", url: "https://example.com/" },
    ],
  })

  test("the passage quoted, the answer, then the sources as links", () => {
    expect(body).toBe(
      [
        "> the halting problem\n> is undecidable",
        "It means no program can decide [1].",
        "**Sources**\n- [Halting \\[problem\\]](https://en.wikipedia.org/wiki/Halting_problem)\n- [https://example.com/](https://example.com/)",
      ].join("\n\n"),
    )
  })

  test("no sources, no Sources list", () => {
    expect(explainedNoteBody({ selection: "x", content: "y", results: [] })).toBe("> x\n\ny")
  })

  test("parses back into the passage and the rest", () => {
    const { selection, answer } = parseExplainedNote(body)
    expect(selection).toBe("the halting problem\nis undecidable")
    expect(answer.startsWith("It means")).toBe(true)
    expect(answer).toContain("**Sources**")
  })

  test("its title is the passage", () => {
    expect(noteTitle({ body, kind: "explained" })).toBe("the halting problem")
    expect(noteTitle({ body: "", kind: "explained" })).toBe("Explanation")
    expect(noteTitle({ body: "\n\n" })).toBe("Untitled note")
  })
})
