import { describe, expect, test } from "bun:test"

import type { McpResource, UploadedFile, UrlBookmark } from "@/shared/types"

import { sourceItemCount, sourceItems, type SourceItemsInput } from "./source-items"

const file = (id: string, name = id): UploadedFile =>
  ({ id, name, size: 1, type: "text/plain", uploadedAt: new Date(0) }) as UploadedFile

const page = (id: string, over: Partial<UrlBookmark> = {}): UrlBookmark => ({
  id,
  workspaceId: "w",
  url: `https://example.com/${id}`,
  title: id,
  content: "",
  contentTruncated: false,
  fetchedAt: new Date(0),
  contentHash: "",
  createdAt: new Date(0),
  updatedAt: new Date(0),
  ...over,
})

const res = (id: string, over: Partial<McpResource> = {}): McpResource => ({
  id,
  workspaceId: "w",
  serverId: "s",
  uri: `notes://${id}`,
  name: id,
  addedAt: new Date(0),
  ...over,
})

const none = { workspace: [], chat: [], ticked: [] }
const input = (over: Partial<SourceItemsInput>): SourceItemsInput => ({
  files: none,
  webPages: none,
  mcpResources: none,
  ...over,
})

describe("sourceItems", () => {
  test("this chat's items first and always ticked; workspace items follow their tick", () => {
    const out = sourceItems(
      input({ files: { workspace: [file("a"), file("b")], chat: [file("p")], ticked: ["b"] } }),
    )
    expect(out.files.map((i) => [i.row.id, i.lane, i.ticked])).toEqual([
      ["p", "chat", true],
      ["a", "workspace", false],
      ["b", "workspace", true],
    ])
    expect(out.files.every((i) => i.kind === "file")).toBe(true)
  })

  test("an id in both lanes is listed once, as this chat's", () => {
    const out = sourceItems(
      input({ webPages: { workspace: [page("x")], chat: [page("x")], ticked: [] } }),
    )
    expect(out.webPages).toHaveLength(1)
    expect(out.webPages[0]).toMatchObject({ kind: "webPage", lane: "chat", ticked: true })
  })

  test("each kind keeps its own lanes and ticks", () => {
    const out = sourceItems(
      input({
        files: { workspace: [file("f")], chat: [], ticked: ["f"] },
        webPages: { workspace: [page("w")], chat: [], ticked: [] },
        mcpResources: { workspace: [res("r")], chat: [res("q")], ticked: ["r"] },
      }),
    )
    expect(out.files[0]).toMatchObject({ kind: "file", ticked: true })
    expect(out.webPages[0]).toMatchObject({ kind: "webPage", ticked: false })
    expect(out.mcpResources.map((i) => [i.row.id, i.kind, i.lane, i.ticked])).toEqual([
      ["q", "mcpResource", "chat", true],
      ["r", "mcpResource", "workspace", true],
    ])
    expect(sourceItemCount(out)).toBe(4)
  })

  test("a search matches names, titles, URLs, URIs and server names, any case", () => {
    const base = input({
      files: { workspace: [file("1", "Budget.xlsx"), file("2", "notes.md")], chat: [], ticked: [] },
      webPages: {
        workspace: [page("a", { title: "Tea history" }), page("b", { url: "https://budget.example/x" })],
        chat: [],
        ticked: [],
      },
      mcpResources: {
        workspace: [res("r1", { name: "README" }), res("r2", { serverId: "gh", name: "x", uri: "y" })],
        chat: [],
        ticked: [],
      },
      serverNames: new Map([["gh", "GitHub Budget"]]),
    })
    const out = sourceItems({ ...base, query: "  BUDGET " })
    expect(out.files.map((i) => i.row.id)).toEqual(["1"])
    expect(out.webPages.map((i) => i.row.id)).toEqual(["b"])
    expect(out.mcpResources.map((i) => i.row.id)).toEqual(["r2"])
    expect(sourceItemCount(sourceItems({ ...base, query: "" }))).toBe(6)
  })
})
