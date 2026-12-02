/**
 * The right rail's **Saved** tab as data (docs/PLAN-right-rail.md, wave 2):
 * the workspace's artifacts and notes in one list (R9), the filters over
 * it, and **Use in chat** (R7) — a live link from a conversation to a
 * saved item, sent each turn with the item's latest text.
 *
 * A conversation holds the links in two arrays of artifact / note ids
 * (`Conversation.savedItemIds`, `selectedSavedItemIds` — columns
 * `saved_item_ids` / `selected_saved_item_ids`, migration 0053): the items
 * in its Sources, and the ticked subset. The two tables' uuids don't
 * collide, so one id names one item.
 *
 * Pure.
 */

import type { Artifact, ArtifactKind, Conversation, Note, NoteKind } from "./types"

/** The tab's one-line explanation (R6). */
export const SAVED_EXPLANATION = "Things you kept from chats. Use in chat to give one to the AI."

/** The filters (R9). `docs` is every artifact ("Code & docs"). */
export type SavedFilter = "all" | "docs" | "notes" | "explained"

export const SAVED_FILTERS: ReadonlyArray<{ id: SavedFilter; label: string }> = [
  { id: "all", label: "All" },
  { id: "docs", label: "Code & docs" },
  { id: "notes", label: "Notes" },
  { id: "explained", label: "Explained" },
]

export type SavedItem =
  | { type: "artifact"; id: string; row: Artifact }
  | { type: "note"; id: string; row: Note }

export const noteKind = (n: Pick<Note, "kind">): NoteKind => n.kind ?? "note"

/** Artifact kinds whose text can be given to the AI (D5: text first). */
const TEXT_ARTIFACT_KINDS: ReadonlySet<ArtifactKind> = new Set(["code", "markdown", "json", "table"])

/** Whether **Use in chat** is offered: notes, and text artifacts. */
export function canUseInChat(item: SavedItem): boolean {
  return item.type === "note" || TEXT_ARTIFACT_KINDS.has(item.row.kind)
}

/** When an item was made — the list's order. */
export const savedItemTime = (item: SavedItem): number => new Date(item.row.createdAt).getTime()

export interface SavedListInput {
  artifacts: readonly Artifact[]
  notes: readonly Note[]
  filter?: SavedFilter
  /** The **This chat** switch: only items that came from this conversation. */
  conversationId?: string | null
  query?: string
}

function matchesFilter(item: SavedItem, filter: SavedFilter): boolean {
  if (filter === "all") return true
  if (filter === "docs") return item.type === "artifact"
  if (item.type !== "note") return false
  return filter === "explained" ? noteKind(item.row) === "explained" : noteKind(item.row) === "note"
}

function matchesQuery(item: SavedItem, q: string): boolean {
  if (!q) return true
  const fields = item.type === "artifact" ? [item.row.title, item.row.content] : [item.row.body]
  return fields.some((f) => f.toLowerCase().includes(q))
}

/**
 * The Saved list: artifacts and notes (already scoped to the workspace by
 * the caller), filtered, newest first. A pinned artifact (its Pin button)
 * stays on top, as it did in the Artifacts tab.
 */
export function savedList(input: SavedListInput): SavedItem[] {
  const filter = input.filter ?? "all"
  const q = input.query?.trim().toLowerCase() ?? ""
  const all: SavedItem[] = [
    ...input.artifacts.map((row): SavedItem => ({ type: "artifact", id: row.id, row })),
    ...input.notes.map((row): SavedItem => ({ type: "note", id: row.id, row })),
  ]
  return all
    .filter(
      (item) =>
        matchesFilter(item, filter) &&
        (input.conversationId == null || item.row.conversationId === input.conversationId) &&
        matchesQuery(item, q),
    )
    .sort((a, b) => {
      const pa = a.type === "artifact" && a.row.pinned ? 1 : 0
      const pb = b.type === "artifact" && b.row.pinned ? 1 : 0
      if (pa !== pb) return pb - pa
      return savedItemTime(b) - savedItemTime(a)
    })
}

/** How many items each filter shows (the filter chips' counts). */
export function savedFilterCounts(input: Omit<SavedListInput, "filter">): Record<SavedFilter, number> {
  const out = { all: 0, docs: 0, notes: 0, explained: 0 } as Record<SavedFilter, number>
  for (const item of savedList({ ...input, filter: "all" })) {
    out.all += 1
    if (item.type === "artifact") out.docs += 1
    else if (noteKind(item.row) === "explained") out.explained += 1
    else out.notes += 1
  }
  return out
}

// --- Use in chat ------------------------------------------------------------

type SavedLinks = Pick<Conversation, "savedItemIds" | "selectedSavedItemIds">

const orUndefined = (ids: string[]): string[] | undefined => (ids.length > 0 ? ids : undefined)

/** **Use in chat**: the item joins the chat's Sources, ticked. */
export function addSavedLink<C extends SavedLinks>(c: C, id: string): C {
  const used = c.savedItemIds ?? []
  const ticked = c.selectedSavedItemIds ?? []
  if (used.includes(id) && ticked.includes(id)) return c
  return {
    ...c,
    savedItemIds: used.includes(id) ? used : [...used, id],
    selectedSavedItemIds: ticked.includes(id) ? ticked : [...ticked, id],
  }
}

/** The row's tick in Sources. A link the chat doesn't hold is left alone. */
export function toggleSavedLinkTick<C extends SavedLinks>(c: C, id: string): C {
  if (!(c.savedItemIds ?? []).includes(id)) return c
  const ticked = c.selectedSavedItemIds ?? []
  return {
    ...c,
    selectedSavedItemIds: orUndefined(
      ticked.includes(id) ? ticked.filter((x) => x !== id) : [...ticked, id],
    ),
  }
}

/** The row's ×: the link goes; the saved item is untouched. */
export function removeSavedLink<C extends SavedLinks>(c: C, id: string): C {
  const used = c.savedItemIds ?? []
  const ticked = c.selectedSavedItemIds ?? []
  if (!used.includes(id) && !ticked.includes(id)) return c
  return {
    ...c,
    savedItemIds: orUndefined(used.filter((x) => x !== id)),
    selectedSavedItemIds: orUndefined(ticked.filter((x) => x !== id)),
  }
}

/** Drop links to ids that are gone (a deleted item, a cascade). Returns
 *  the conversation itself when nothing changed. */
export function pruneSavedLinks<C extends SavedLinks>(c: C, live: (id: string) => boolean): C {
  const used = c.savedItemIds ?? []
  const ticked = c.selectedSavedItemIds ?? []
  const keptUsed = used.filter(live)
  const keptTicked = ticked.filter((id) => live(id) && keptUsed.includes(id))
  if (keptUsed.length === used.length && keptTicked.length === ticked.length) return c
  return { ...c, savedItemIds: orUndefined(keptUsed), selectedSavedItemIds: orUndefined(keptTicked) }
}

/** A chat's linked items, in the order they were added; unknown ids drop. */
export interface LinkedSavedItem {
  item: SavedItem
  ticked: boolean
}

export function linkedSavedItems(
  c: SavedLinks | null | undefined,
  slices: { artifacts: readonly Artifact[]; notes: readonly Note[] },
): LinkedSavedItem[] {
  if (!c) return []
  const ticked = new Set(c.selectedSavedItemIds ?? [])
  const artifacts = new Map(slices.artifacts.map((a) => [a.id, a]))
  const notes = new Map(slices.notes.map((n) => [n.id, n]))
  const out: LinkedSavedItem[] = []
  for (const id of new Set(c.savedItemIds ?? [])) {
    const a = artifacts.get(id)
    const n = a ? undefined : notes.get(id)
    const item: SavedItem | null = a
      ? { type: "artifact", id, row: a }
      : n
        ? { type: "note", id, row: n }
        : null
    if (item && canUseInChat(item)) out.push({ item, ticked: ticked.has(id) })
  }
  return out
}

/** The items a turn sends: linked, ticked, text. */
export function savedItemsToSend(
  c: SavedLinks | null | undefined,
  slices: { artifacts: readonly Artifact[]; notes: readonly Note[] },
): SavedItem[] {
  return linkedSavedItems(c, slices)
    .filter((l) => l.ticked)
    .map((l) => l.item)
}

// --- What an item is called and says ------------------------------------------

/** A note's first non-empty line, plain — its title in lists. */
export function noteTitle(note: Pick<Note, "body" | "kind">): string {
  const parsed = noteKind(note) === "explained" ? parseExplainedNote(note.body) : null
  const source = parsed?.selection || note.body
  const line = source
    .split("\n")
    .map((l) => l.replace(/^\s*(?:[#>*-]+\s*)+/, "").trim())
    .find((l) => l.length > 0)
  if (!line) return noteKind(note) === "explained" ? "Explanation" : "Untitled note"
  return line.length > 80 ? `${line.slice(0, 79)}…` : line
}

export function savedItemTitle(item: SavedItem): string {
  return item.type === "artifact" ? item.row.title || "Untitled" : noteTitle(item.row)
}

/** The item's text as the AI gets it: an artifact's current content (its
 *  latest version), a note's body. */
export function savedItemText(item: SavedItem): string {
  return item.type === "artifact" ? item.row.content : item.row.body
}

const LANGUAGE_EXT: Record<string, string> = {
  javascript: "js",
  typescript: "ts",
  python: "py",
  ruby: "rb",
  rust: "rs",
  shell: "sh",
  bash: "sh",
  markdown: "md",
  yaml: "yml",
}

/** The file name an item goes to the AI under, e.g. `Q3 plan.md`. */
export function savedItemFileName(item: SavedItem): string {
  const base = savedItemTitle(item).replace(/[\\/:*?"<>|\n\r\t]+/g, " ").trim().slice(0, 120) || "saved"
  let ext = "md"
  if (item.type === "artifact") {
    const k = item.row.kind
    if (k === "json" || k === "table") ext = "json"
    else if (k === "code") {
      const lang = (item.row.language ?? "").toLowerCase().trim()
      ext = LANGUAGE_EXT[lang] ?? (/^[a-z0-9+#]{1,8}$/.test(lang) ? lang : "txt")
    }
  }
  return base.toLowerCase().endsWith(`.${ext}`) ? base : `${base}.${ext}`
}

export function savedItemMimeType(item: SavedItem): string {
  if (item.type === "note") return "text/markdown"
  const k = item.row.kind
  if (k === "json" || k === "table") return "application/json"
  if (k === "markdown") return "text/markdown"
  return "text/plain"
}

// --- Explained notes (R8) ------------------------------------------------------

export interface ExplainedNoteInput {
  /** The passage that was explained. */
  selection: string
  /** The answer (markdown). */
  content: string
  /** Its web sources. */
  results?: ReadonlyArray<{ title: string; url: string }>
}

/**
 * An Explain answer as a note body: the passage quoted, the answer, then
 * its web sources as a markdown link list.
 */
export function explainedNoteBody(input: ExplainedNoteInput): string {
  const quote = input.selection
    .trim()
    .split("\n")
    .map((l) => `> ${l}`.trimEnd())
    .join("\n")
  const parts = [quote, input.content.trim()]
  const sources = (input.results ?? []).filter((r) => r.url)
  if (sources.length > 0) {
    const escape = (s: string) => s.replace(/([[\]])/g, "\\$1")
    parts.push(
      ["**Sources**", ...sources.map((r) => `- [${escape(r.title || r.url)}](${r.url})`)].join("\n"),
    )
  }
  return parts.filter((p) => p.length > 0).join("\n\n")
}

/** The quoted passage and the rest, from an explained note's body (as
 *  `explainedNoteBody` wrote it; an edited body still reads). */
export function parseExplainedNote(body: string): { selection: string; answer: string } {
  const lines = body.split("\n")
  let i = 0
  const quoted: string[] = []
  while (i < lines.length && /^>/.test(lines[i])) {
    quoted.push(lines[i].replace(/^>\s?/, ""))
    i += 1
  }
  return { selection: quoted.join("\n").trim(), answer: lines.slice(i).join("\n").trim() }
}
