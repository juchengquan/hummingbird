---
paths:
  - "apps/web/lib/client/{hooks,files,store}/**"
  - "apps/web/components/{panels,sidebars}/**"
  - "apps/web/app/layout.tsx"
---

# App state

## State Management

The app uses **Zustand** with localStorage persistence
(`lib/client/hooks/use-store.ts`):

- **Main store (`useStore`)**: Panel visibility, theme, conversations, messages, files, editor content
- **Session store (`useSessionStore`)**: Ephemeral state using sessionStorage (selected files for current session)

Key store interfaces:
```typescript
interface Conversation { id, title, messages[], createdAt, updatedAt, pinned }
interface Message { id, role: 'user' | 'assistant', content, timestamp }
interface UploadedFile { id, name, size, type, uploadedAt }
```

The store persists: theme, conversations, activeConversationId, files, documentContent, panel states, and panel widths.

**Slice layout** (`docs/_done/PLAN-store-slice-split.md`). `use-store.ts` is a
thin composition + re-export hub: `AppState` is the union of per-entity
slice interfaces, and the `create()` body is one spread per slice. Each
slice lives in `lib/client/hooks/store/slices/<entity>.ts` and exports a
`<Name>Slice` interface + a `create<Name>Slice` factory (the standard
Zustand "slices pattern", typed against the full `StoreState` via
`SliceCreator<T>` so a slice can read siblings through `get()`). Slices:
`ui`, `chat`, `workspaces`, `conversations`, `messages`, `documents`,
`files`, `resources`, `conversation-files`, `mcp`, `url-bookmarks`,
`notes`, `artifacts`, `project-tasks`, `prompts`, `agents`,
`account-instructions`, `user-skills`. Selector
hooks (`useActiveWorkspace`, etc.) live beside their slice and are
re-exported from `use-store.ts` so consumer import paths don't change.

To find a mutator, open the slice named for its entity (e.g.
`deleteWorkspace` → `store/slices/workspaces.ts`). Cross-entity cascades
(`deleteWorkspace`, `deleteConversation`, `forkConversation`, file/MCP/
bookmark removals) live in the owning slice and reach siblings through
the shared `set`/`get`. The persist plumbing is split out too:
`store/migrate.ts` (`runMigrations` + `STORE_VERSION`) and
`store/persist.ts` (`partializeState` + `reviveAndPruneState`). **The
persisted localStorage shape + `STORE_VERSION` are a frozen contract** —
`store/persist.test.ts` pins the exact persisted key set, so adding or
removing a persisted key needs a matching `runMigrations` step + version
bump.

**Large blobs stay out of localStorage** (v32). `UploadedFile.imageDataUrl`
and `extractedFullText` live in IndexedDB (`lib/client/files/blob-fields.ts`);
`partializeState` strips them only once IndexedDB has committed them, and
they're usually absent from the in-memory row after a reload — read them via
`getFileBlobFields` / `getFileImageDataUrl(s)` / `useFileBlobFields`, never
`file.imageDataUrl` directly. A localStorage quota failure shows a
once-per-session toast (`store/quota-toast.ts`).

## Panel System

Uses Shadcn UI's `SidebarProvider` for a multi-panel layout:
- **AppSidebar**: Main navigation (left)
- **ChatSidebar**: Chat sessions list
- **SourcesSidebar**: File management
- **EditorSidebar**: Rich text editor (Plate.js)

Each panel is resizable and independently toggleable via the Zustand store.

## Theme

Default theme is `'dark'`. Theme is initialized synchronously from localStorage to prevent flash. Uses `suppressHydrationWarning` on the html element.

## Hydration Handling

Client-only time formatting is used to avoid hydration mismatches:
```typescript
function MessageTime({ timestamp }) {
  const [time, setTime] = useState("")
  useEffect(() => { setTime(formatTime(timestamp)) }, [timestamp])
  if (!time) return null
  return <>{time}</>
}
```
