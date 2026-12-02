import "client-only"

import { deleteFileBlobFields } from "@/client/files/blob-fields"
import { deleteBlob as deleteLocalBlob } from "@/client/files/local-store"
import type { AttachmentKind } from "@/shared/attachments"
import type {
  Conversation,
  ConversationFile,
  ConversationMcpResource,
  ConversationUrlBookmark,
  McpResource,
  McpResourceBinding,
  Resource,
  UploadedFile,
  UrlBookmark,
} from "@/shared/types"

/**
 * Cascade helpers for source attachments.
 *
 * Three lane pairs (files + MCP resources + URL bookmarks) used to
 * have three near-identical "drop join → check refs → maybe tombstone"
 * blocks scattered across `use-store.ts`. This module consolidates
 * the ref-counting + tombstone logic into two pure helpers; callers
 * compose the resulting deltas inside a single Zustand `set()`.
 *
 * See `docs/PLAN-attachments-polymorphism.md` for the design.
 */

export type AttachmentRef = { kind: AttachmentKind; id: string }

/**
 * The subset of `AppState` these helpers read. Kept narrow on
 * purpose — the real `AppState` is large and importing it here
 * would create a circular dependency with `use-store.ts`. Each
 * helper accepts the relevant slices and returns a typed patch.
 */
export interface CascadeStateView {
  files: UploadedFile[]
  resources: Resource[]
  conversationFiles: ConversationFile[]
  mcpResources: McpResource[]
  mcpResourceBindings: McpResourceBinding[]
  conversationMcpResources: ConversationMcpResource[]
  urlBookmarks: UrlBookmark[]
  conversationUrlBookmarks: ConversationUrlBookmark[]
  conversations: Conversation[]
}

/**
 * True iff any live reference to the attachment remains across both
 * lanes and all conversations.
 *
 * "Live" means: a workspace-library join row, a conversation-private
 * join row, or the attachment's id ticked in some conversation's
 * `selected*Ids` array. The check ignores tombstoned entities — once
 * an entity is tombstoned its join rows have already been dropped
 * atomically, so a tombstone with live joins shouldn't happen in
 * healthy state; if it does the defensive prune in
 * `onRehydrateStorage` catches it.
 */
export function hasLiveReference(
  state: CascadeStateView,
  ref: AttachmentRef
): boolean {
  switch (ref.kind) {
    case "file":
      return (
        state.resources.some((r) => r.fileId === ref.id) ||
        state.conversationFiles.some((cf) => cf.fileId === ref.id) ||
        state.conversations.some((c) => c.selectedFileIds.includes(ref.id))
      )
    case "mcp_resource":
      return (
        state.mcpResourceBindings.some((b) => b.resourceId === ref.id) ||
        state.conversationMcpResources.some((cmr) => cmr.resourceId === ref.id) ||
        state.conversations.some((c) =>
          (c.selectedMcpResourceIds ?? []).includes(ref.id)
        )
      )
    case "url_bookmark":
      return (
        state.conversationUrlBookmarks.some((cub) => cub.bookmarkId === ref.id) ||
        state.conversations.some((c) =>
          (c.selectedUrlBookmarkIds ?? []).includes(ref.id)
        )
      )
  }
}

/**
 * Pre-computed set of "still live" ids per kind. Built once via
 * `buildLiveRefIndex`, then consumed by `hasLiveRefInIndex` for O(1)
 * membership checks. Used by `gcOrphanedAttachments` so bulk cascades
 * don't pay an O(refs × scan) cost when each ref's liveness is checked
 * against the same state.
 *
 * The "live" definition matches `hasLiveReference` exactly; the index
 * is just a faster representation of the same answer. Set entries are
 * the *attachment* ids (file id, mcp resource id, url bookmark id) —
 * any id present in the relevant set has at least one live ref. Ids
 * NOT present are orphan candidates.
 */
interface LiveRefIndex {
  files: Set<string>
  mcpResources: Set<string>
  urlBookmarks: Set<string>
}

function buildLiveRefIndex(state: CascadeStateView): LiveRefIndex {
  const files = new Set<string>()
  for (const r of state.resources) files.add(r.fileId)
  for (const cf of state.conversationFiles) files.add(cf.fileId)
  for (const c of state.conversations) {
    for (const id of c.selectedFileIds) files.add(id)
  }

  const mcpResources = new Set<string>()
  for (const b of state.mcpResourceBindings) mcpResources.add(b.resourceId)
  for (const cmr of state.conversationMcpResources) mcpResources.add(cmr.resourceId)
  for (const c of state.conversations) {
    for (const id of c.selectedMcpResourceIds ?? []) mcpResources.add(id)
  }

  const urlBookmarks = new Set<string>()
  for (const cub of state.conversationUrlBookmarks) urlBookmarks.add(cub.bookmarkId)
  for (const c of state.conversations) {
    for (const id of c.selectedUrlBookmarkIds ?? []) urlBookmarks.add(id)
  }

  return { files, mcpResources, urlBookmarks }
}

function hasLiveRefInIndex(index: LiveRefIndex, ref: AttachmentRef): boolean {
  switch (ref.kind) {
    case "file":
      return index.files.has(ref.id)
    case "mcp_resource":
      return index.mcpResources.has(ref.id)
    case "url_bookmark":
      return index.urlBookmarks.has(ref.id)
  }
}

/**
 * Best-effort, fire-and-forget cleanup of everything this device keeps
 * for a file outside localStorage: the raw blob (`local-store`) and the
 * IndexedDB-backed `imageDataUrl` / `extractedFullText`
 * (`blob-fields`). Called wherever a file is tombstoned.
 */
export function deleteFileLocalData(fileId: string): void {
  void deleteLocalBlob(fileId)
  void deleteFileBlobFields(fileId)
}

/**
 * Patch shape returned by `gcOrphanedAttachment`. Callers spread
 * this into the partial they pass to `set()`. Empty object when the
 * attachment still has live refs (no-op).
 */
export interface CascadePatch {
  files?: UploadedFile[]
  mcpResources?: McpResource[]
  urlBookmarks?: UrlBookmark[]
}

/**
 * Bulk-tombstone a set of entity ids unconditionally — i.e. without
 * checking liveness first. Used by `deleteWorkspace` for workspace-
 * children that are scoped to the deleted workspace: their existence
 * has been invalidated by the workspace going away, not by a
 * ref-count dropping to zero. Saves three near-identical
 * `state.X.map(x => set.has(x.id) ? tombstoneX(x) : x)` blocks at
 * the call site.
 *
 * Files get `deleteFileLocalData` fired as a side effect, same as the
 * GC-driven tombstone path.
 */
export function bulkTombstoneByKind(
  state: CascadeStateView,
  kind: AttachmentKind,
  ids: Iterable<string>
): CascadePatch {
  const idSet = ids instanceof Set ? ids : new Set(ids)
  if (idSet.size === 0) return {}
  switch (kind) {
    case "file": {
      for (const id of idSet) deleteFileLocalData(id)
      return {
        files: state.files.map((f) =>
          idSet.has(f.id) && !f.deletedAt ? tombstoneFile(f) : f
        ),
      }
    }
    case "mcp_resource":
      return {
        mcpResources: state.mcpResources.map((r) =>
          idSet.has(r.id) && !r.deletedAt ? tombstoneMcpResource(r) : r
        ),
      }
    case "url_bookmark":
      return {
        urlBookmarks: state.urlBookmarks.map((b) =>
          idSet.has(b.id) && !b.deletedAt ? tombstoneUrlBookmark(b) : b
        ),
      }
  }
}

/**
 * Per-kind tombstone-patch builder. Assumes the liveness check
 * already ran and decided the entity is an orphan — this just
 * produces the slice update. Internal so the only public path is
 * `gcOrphanedAttachment` / `gcOrphanedAttachments`, both of which
 * gate on liveness first.
 */
function tombstonePatch(
  state: CascadeStateView,
  ref: AttachmentRef
): CascadePatch {
  switch (ref.kind) {
    case "file": {
      deleteFileLocalData(ref.id)
      return {
        files: state.files.map((f) =>
          f.id === ref.id && !f.deletedAt ? tombstoneFile(f) : f
        ),
      }
    }
    case "mcp_resource":
      return {
        mcpResources: state.mcpResources.map((r) =>
          r.id === ref.id && !r.deletedAt ? tombstoneMcpResource(r) : r
        ),
      }
    case "url_bookmark":
      return {
        urlBookmarks: state.urlBookmarks.map((b) =>
          b.id === ref.id && !b.deletedAt ? tombstoneUrlBookmark(b) : b
        ),
      }
  }
}

/**
 * If the attachment has no live references, tombstone its underlying
 * entity. Fires `deleteFileLocalData` for files as a side effect
 * (best-effort IDB cleanup).
 *
 * Caller composes the returned patch inside a single `set()`:
 *
 *   set((state) => {
 *     const newJoins = state.conversationFiles.filter(…)
 *     const post = { ...state, conversationFiles: newJoins }
 *     const orphan = gcOrphanedAttachment(post, { kind: 'file', id: fileId })
 *     return { conversationFiles: newJoins, ...orphan }
 *   })
 *
 * The "compose against post-drop state" pattern matters: the helper
 * needs to see the state *after* the join was removed, otherwise
 * the ref-count check returns the wrong answer.
 *
 * Single-ref helper — uses `.some()` scans for liveness. Use
 * `gcOrphanedAttachments` (plural) for bulk cascades; it builds a
 * shared index once instead of re-scanning per ref.
 */
export function gcOrphanedAttachment(
  state: CascadeStateView,
  ref: AttachmentRef
): CascadePatch {
  if (hasLiveReference(state, ref)) return {}
  return tombstonePatch(state, ref)
}

/**
 * Bulk variant: de-dup refs internally by `(kind, id)`, share a single
 * pre-computed liveness index across the loop, and fold each
 * tombstone patch onto the running view so the next iteration's
 * tombstone composes correctly with the previous one's.
 *
 * Used by `deleteConversation` / `deleteWorkspace`-style bulk
 * cascades. The index pre-pass is O(joins + selections); per-ref
 * checks are O(1) — drops the per-call cost from
 * O(refs × state-scan) to O(state + refs).
 *
 * Building the index from `state` (not the per-iteration `view`) is
 * safe because liveness reads from `resources` / `conversationFiles`
 * / `conversations.selected*Ids` — none of which change when we
 * tombstone an entity in `files` / `mcpResources` / `urlBookmarks`.
 */
export function gcOrphanedAttachments(
  state: CascadeStateView,
  refs: AttachmentRef[]
): CascadePatch {
  if (refs.length === 0) return {}

  const index = buildLiveRefIndex(state)
  let view: CascadeStateView = state
  let patch: CascadePatch = {}
  const seen = new Set<string>()
  for (const ref of refs) {
    const key = `${ref.kind}:${ref.id}`
    if (seen.has(key)) continue
    seen.add(key)
    if (hasLiveRefInIndex(index, ref)) continue
    const next = tombstonePatch(view, ref)
    if (next.files) view = { ...view, files: next.files }
    if (next.mcpResources) view = { ...view, mcpResources: next.mcpResources }
    if (next.urlBookmarks) view = { ...view, urlBookmarks: next.urlBookmarks }
    patch = { ...patch, ...next }
  }
  return patch
}

// ---------------------------------------------------------------------------
// Per-kind tombstone helpers
//
// These stay separate because each kind keeps a different set of
// identifying fields (file: id/name/size/type/uploadedAt; MCP:
// id/workspaceId/serverId/uri/name; URL: id/workspaceId/url/title/
// content_hash/...). Folding into a single helper would lose the
// per-shape type safety the GC depends on.
// ---------------------------------------------------------------------------

export function tombstoneFile(file: UploadedFile): UploadedFile {
  return {
    id: file.id,
    name: file.name,
    size: file.size,
    type: file.type,
    uploadedAt: file.uploadedAt,
    deletedAt: new Date(),
  }
}

export function tombstoneMcpResource(resource: McpResource): McpResource {
  return {
    id: resource.id,
    workspaceId: resource.workspaceId,
    serverId: resource.serverId,
    uri: resource.uri,
    name: resource.name,
    addedAt: resource.addedAt,
    deletedAt: new Date(),
  }
}

export function tombstoneUrlBookmark(bookmark: UrlBookmark): UrlBookmark {
  return {
    id: bookmark.id,
    workspaceId: bookmark.workspaceId,
    url: bookmark.url,
    title: bookmark.title,
    content: "",
    contentTruncated: false,
    fetchedAt: bookmark.fetchedAt,
    contentHash: bookmark.contentHash,
    createdAt: bookmark.createdAt,
    updatedAt: bookmark.updatedAt,
    deletedAt: new Date(),
  }
}

// ---------------------------------------------------------------------------
// Fork-time helpers: inherit the source conversation's attachments onto
// the fork. Split in two because the two halves consume different inputs:
//
//   - `cloneAttachmentSelections(source)` — pure, just the source row;
//     produces the three `selected*Ids` fields for the new Conversation
//     literal. Workspace-ticked attachments.
//   - `forkConversationJoins(state, sourceId, forkId, newId)` — needs
//     access to the join tables; returns three arrays of new join rows
//     pointing at `forkId`. Conversation-private attachments.
//
// Co-located so a future "fourth attachment kind" only has to touch this
// module to make forks inherit it.
// ---------------------------------------------------------------------------

/** Type alias for the `selected*Ids` triple on a Conversation. Both
 *  optional fields preserve their `undefined` semantics from the source
 *  so the partialized Zustand store doesn't serialize empty arrays. */
export type ConversationSelectionFields = Pick<
  Conversation,
  | "selectedFileIds"
  | "selectedMcpResourceIds"
  | "selectedUrlBookmarkIds"
  | "fileRetrievalModes"
  | "savedItemIds"
  | "selectedSavedItemIds"
>

export function cloneAttachmentSelections(
  source: Conversation
): ConversationSelectionFields {
  return {
    selectedFileIds: [...source.selectedFileIds],
    selectedMcpResourceIds: source.selectedMcpResourceIds
      ? [...source.selectedMcpResourceIds]
      : undefined,
    selectedUrlBookmarkIds: source.selectedUrlBookmarkIds
      ? [...source.selectedUrlBookmarkIds]
      : undefined,
    // Carry retrieval-mode overrides forward — branching is
    // "continue this same chat," same rationale as the other
    // selection fields. Cloned defensively so the fork can't mutate
    // the source's map.
    fileRetrievalModes: source.fileRetrievalModes
      ? { ...source.fileRetrievalModes }
      : undefined,
    // Saved items in use (Use in chat) go with the branch too.
    savedItemIds: source.savedItemIds ? [...source.savedItemIds] : undefined,
    selectedSavedItemIds: source.selectedSavedItemIds
      ? [...source.selectedSavedItemIds]
      : undefined,
  }
}

/** Map of `AttachmentKind` → the matching `selected*Ids` field name
 *  on `Conversation`. Pinned here so the strip helper can map a kind
 *  to the right array without a chain of `if`s, and so unrelated code
 *  (selection bus, debug logs) can reuse the same mapping. */
export const SELECTION_FIELD_BY_KIND = {
  file: "selectedFileIds",
  mcp_resource: "selectedMcpResourceIds",
  url_bookmark: "selectedUrlBookmarkIds",
} as const satisfies Record<AttachmentKind, keyof ConversationSelectionFields>

/** Strip a single attachment id from every conversation's `selected*Ids`
 *  array for its kind. Returns a new conversations array — identity-
 *  stable for conversations that didn't reference the id (so React
 *  selector hooks don't churn). Keep the per-call cost low: scan once,
 *  rebuild only the touched conversations.
 *
 *  Mirrors the inline pattern that lived in `files.ts`, `resources.ts`,
 *  `conversation-files.ts`, `url-bookmarks.ts`, and `mcp.ts`. */
export function stripSelectionId(
  conversations: Conversation[],
  kind: AttachmentKind,
  id: string
): Conversation[] {
  const field = SELECTION_FIELD_BY_KIND[kind]
  return conversations.map((c) => {
    const current = c[field]
    if (!current || !current.includes(id)) return c
    return { ...c, [field]: current.filter((x) => x !== id) }
  })
}

export interface ForkedJoins {
  conversationFiles: ConversationFile[]
  conversationMcpResources: ConversationMcpResource[]
  conversationUrlBookmarks: ConversationUrlBookmark[]
}

export function forkConversationJoins(
  state: Pick<
    CascadeStateView,
    "conversationFiles" | "conversationMcpResources" | "conversationUrlBookmarks"
  >,
  sourceId: string,
  forkId: string,
  newId: () => string
): ForkedJoins {
  return {
    conversationFiles: state.conversationFiles
      .filter((cf) => cf.conversationId === sourceId)
      .map((cf) => ({
        id: newId(),
        conversationId: forkId,
        fileId: cf.fileId,
        addedAt: new Date(),
      })),
    conversationMcpResources: state.conversationMcpResources
      .filter((cmr) => cmr.conversationId === sourceId)
      .map((cmr) => ({
        id: newId(),
        conversationId: forkId,
        resourceId: cmr.resourceId,
        addedAt: new Date(),
      })),
    conversationUrlBookmarks: state.conversationUrlBookmarks
      .filter((cub) => cub.conversationId === sourceId)
      .map((cub) => ({
        id: newId(),
        conversationId: forkId,
        bookmarkId: cub.bookmarkId,
        addedAt: new Date(),
      })),
  }
}
