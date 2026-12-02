import "client-only"

/**
 * The right rail's Sources tab as data (docs/PLAN-right-rail.md, wave 1):
 * every file, web page and MCP resource the AI can read in this chat, in
 * the two lanes `context-sources.ts` sends — the workspace's items, ticked
 * on or off for the conversation (`selectedFileIds` /
 * `selectedUrlBookmarkIds` / `selectedMcpResourceIds`), and the items that
 * belong to this chat only (the `conversation*` join rows), which are
 * always read (D1).
 *
 * Per kind: this chat's items first, then the workspace's; an id in both
 * lanes is listed once, as this chat's (it is read either way). Rows a
 * search doesn't match drop out.
 *
 * Pure.
 */

import type { McpResource, UploadedFile, UrlBookmark } from "@/shared/types"

export type SourceKind = "file" | "webPage" | "mcpResource"

/** The label each row carries (R1: kinds visible). */
export const SOURCE_KIND_LABEL: Record<SourceKind, string> = {
  file: "file",
  webPage: "web page",
  mcpResource: "MCP resource",
}

export interface SourceItem<T> {
  kind: SourceKind
  /** `chat`: belongs to this conversation only — always read. */
  lane: "workspace" | "chat"
  /** Read by the AI on this chat's next turn. */
  ticked: boolean
  row: T
}

interface Lane<T> {
  workspace: readonly T[]
  chat: readonly T[]
  /** The conversation's ticked workspace ids. */
  ticked: readonly string[]
}

export interface SourceItemsInput {
  files: Lane<UploadedFile>
  webPages: Lane<UrlBookmark>
  mcpResources: Lane<McpResource>
  /** MCP server names by id — a search matches the server too. */
  serverNames?: ReadonlyMap<string, string>
  query?: string
}

export interface SourceItems {
  files: SourceItem<UploadedFile>[]
  webPages: SourceItem<UrlBookmark>[]
  mcpResources: SourceItem<McpResource>[]
}

function lane<T extends { id: string }>(
  kind: SourceKind,
  input: Lane<T>,
  matches: (row: T) => boolean,
): SourceItem<T>[] {
  const ticked = new Set(input.ticked)
  const seen = new Set<string>()
  const out: SourceItem<T>[] = []
  for (const row of input.chat) {
    if (seen.has(row.id)) continue
    seen.add(row.id)
    if (matches(row)) out.push({ kind, lane: "chat", ticked: true, row })
  }
  for (const row of input.workspace) {
    if (seen.has(row.id)) continue
    seen.add(row.id)
    if (matches(row)) out.push({ kind, lane: "workspace", ticked: ticked.has(row.id), row })
  }
  return out
}

export function sourceItems(input: SourceItemsInput): SourceItems {
  const q = input.query?.trim().toLowerCase() ?? ""
  const has = (...fields: (string | undefined)[]) =>
    !q || fields.some((f) => f?.toLowerCase().includes(q))
  return {
    files: lane("file", input.files, (f) => has(f.name)),
    webPages: lane("webPage", input.webPages, (b) => has(b.title, b.url)),
    mcpResources: lane("mcpResource", input.mcpResources, (r) =>
      has(r.name, r.uri, input.serverNames?.get(r.serverId)),
    ),
  }
}

/** How many items the tab lists (the rail's badge). */
export function sourceItemCount(items: SourceItems): number {
  return items.files.length + items.webPages.length + items.mcpResources.length
}
