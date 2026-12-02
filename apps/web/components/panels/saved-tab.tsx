"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { format } from "date-fns"
import {
  Bookmark,
  Check,
  ChevronDown,
  ChevronRight,
  Eye,
  Lightbulb,
  MessageSquare,
  MessageSquarePlus,
  Pencil,
  Pin,
  Plus,
  Search,
  Send,
  Star,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"

import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { DeleteConfirmDialog } from "@/components/delete-confirm-dialog"
import { MarkdownPreview } from "@/components/markdown-preview"
import { TabEmptyState } from "@/components/panels/tab-empty-state"
import {
  ArtifactPreviewDialog,
  artifactKindIcon,
} from "@/components/panels/artifact-preview-dialog"
import {
  useActiveConversation,
  useStore,
  useWorkspaceArtifacts,
  useWorkspaceNotes,
} from "@/client/hooks/use-store"
import { useMounted } from "@/client/hooks/use-mounted"
import { copyText } from "@/client/export"
import { artifactMarkdownForEditor } from "@/client/artifacts/artifact-asset"
import { openSavedItemSource } from "@/client/saved/open-saved"
import {
  SAVED_EXPLANATION,
  SAVED_FILTERS,
  canUseInChat,
  noteKind,
  parseExplainedNote,
  savedFilterCounts,
  savedItemTitle,
  savedList,
  type SavedItem,
} from "@/shared/saved-items"
import type { Artifact, Conversation, Message, Note } from "@/shared/types"
import { cn } from "@/shared/utils"

/**
 * The right rail's **Saved** tab (docs/PLAN-right-rail.md R1, R7–R9, wave
 * 2): the workspace's artifacts and notes — explained notes too — in one
 * list, newest first, each with the chat it came from. The AI doesn't read
 * them; **Use in chat** links a text item to the open chat's Sources, and
 * each turn sends its latest version.
 *
 * Filters All / Code & docs / Notes / Explained (`savedFilter` in the
 * store, so `openSavedTab` can pick one) and a **This chat** switch.
 */
export function SavedTab() {
  const artifacts = useWorkspaceArtifacts()
  const notes = useWorkspaceNotes()
  const conversation = useActiveConversation()
  const conversations = useStore((s) => s.conversations)
  const filter = useStore((s) => s.savedFilter)
  const setFilter = useStore((s) => s.setSavedFilter)
  const focusId = useStore((s) => s.savedFocusId)
  const setFocusId = useStore((s) => s.setSavedFocusId)
  const createNote = useStore((s) => s.createNote)
  const deleteNote = useStore((s) => s.deleteNote)
  const deleteArtifact = useStore((s) => s.deleteArtifact)
  const togglePinArtifact = useStore((s) => s.togglePinArtifact)
  const updateArtifactTitle = useStore((s) => s.updateArtifactTitle)
  const updateArtifactContent = useStore((s) => s.updateArtifactContent)
  const appendToActiveDocumentOrCreate = useStore((s) => s.appendToActiveDocumentOrCreate)
  const requestEditorReload = useStore((s) => s.requestEditorReload)
  const setActiveView = useStore((s) => s.setActiveView)
  const addSavedItemToChat = useStore((s) => s.addSavedItemToChat)
  const removeSavedItemFromChat = useStore((s) => s.removeSavedItemFromChat)
  const mounted = useMounted()

  const [thisChat, setThisChat] = useState(false)
  const [query, setQuery] = useState("")
  const [openArtifactId, setOpenArtifactId] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())
  const [confirmDelete, setConfirmDelete] = useState<SavedItem | null>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const scopeConversationId = thisChat ? conversation?.id ?? null : null
  const items = useMemo(
    () =>
      savedList({
        artifacts,
        notes,
        filter,
        conversationId: thisChat ? scopeConversationId ?? "" : null,
        query,
      }),
    [artifacts, notes, filter, thisChat, scopeConversationId, query]
  )
  const counts = useMemo(
    () =>
      savedFilterCounts({
        artifacts,
        notes,
        conversationId: thisChat ? scopeConversationId ?? "" : null,
      }),
    [artifacts, notes, thisChat, scopeConversationId]
  )
  const total = artifacts.length + notes.length

  const conversationsById = useMemo(
    () => new Map(conversations.map((c) => [c.id, c])),
    [conversations]
  )
  const inChat = useMemo(() => new Set(conversation?.savedItemIds ?? []), [conversation?.savedItemIds])

  // `openSavedTab({ focusId })`: bring the item into view and open it —
  // clearing This chat and the search if they hide it.
  useEffect(() => {
    if (!focusId) return
    if (!items.some((i) => i.id === focusId)) {
      setThisChat(false)
      setQuery("")
    }
    setExpanded((prev) => (prev.has(focusId) ? prev : new Set(prev).add(focusId)))
    const el = listRef.current?.querySelector(`[data-saved-id="${CSS.escape(focusId)}"]`)
    if (el) {
      el.scrollIntoView({ block: "nearest" })
      setFocusId(null)
    }
  }, [focusId, items, setFocusId])

  const toggleExpanded = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const toggleUseInChat = (item: SavedItem) => {
    if (!conversation) return
    if (inChat.has(item.id)) {
      removeSavedItemFromChat(conversation.id, item.id)
      toast.success("Removed from this chat's Sources")
    } else {
      addSavedItemToChat(conversation.id, item.id)
      toast.success("Added to this chat's Sources", {
        description: "Each message sends its latest version.",
      })
    }
  }

  const sendArtifactToEditor = async (a: Artifact) => {
    // Image artifacts embed their resolved URL — never an `hb-blob:`
    // reference (store v34).
    const markdown = await artifactMarkdownForEditor(a)
    if (markdown === null) {
      toast.error("This image isn't available on this device")
      return
    }
    appendToActiveDocumentOrCreate(markdown)
    requestEditorReload()
    setActiveView("editor")
    setOpenArtifactId(null)
    toast.success("Sent to editor")
  }

  const sendNoteToEditor = (n: Note) => {
    if (!n.body.trim()) return
    appendToActiveDocumentOrCreate(n.body)
    requestEditorReload()
    setActiveView("editor")
    toast.success("Sent to editor")
  }

  const handleAddNote = () => {
    // A new note records the open chat as its source (else it's a
    // workspace-level note). Shown even under a filter that hides notes.
    const note = createNote({ conversationId: conversation?.id ?? null, body: "" })
    if (filter === "docs" || filter === "explained") setFilter("all")
    setFocusId(note.id)
  }

  const openArtifact = openArtifactId
    ? artifacts.find((a) => a.id === openArtifactId) ?? null
    : null

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="shrink-0 px-3 pt-2.5 pb-2 border-b border-[var(--border)]">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-xs font-medium text-[var(--foreground)]">Saved</h2>
          {total > 0 && (
            <span className="text-[10px] text-[var(--muted-foreground)] tabular-nums shrink-0">
              {total} {total === 1 ? "item" : "items"}
            </span>
          )}
        </div>
        <p className="mt-0.5 text-[11px] text-[var(--muted-foreground)]">{SAVED_EXPLANATION}</p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleAddNote}
            title="Write a note, kept in this workspace"
            className="h-6 px-2 inline-flex items-center gap-1 rounded-md border border-[var(--border)] text-[11px] text-[var(--muted-foreground)] hover:bg-[var(--accent)] hover:text-[var(--foreground)] transition-colors"
          >
            <Plus size={11} className="shrink-0" />
            New note
          </button>
          <label
            className={cn(
              "ml-auto inline-flex items-center gap-1.5 text-[11px]",
              conversation ? "text-[var(--muted-foreground)]" : "text-[var(--muted-foreground)]/50"
            )}
            title="Only what came from the chat that's open"
          >
            <Switch
              checked={thisChat && !!conversation}
              onCheckedChange={setThisChat}
              disabled={!conversation}
              aria-label="This chat"
              className="scale-90"
            />
            This chat
          </label>
        </div>
        <div
          role="group"
          aria-label="Filter saved items"
          className="mt-2 flex flex-wrap gap-1"
        >
          {SAVED_FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={cn(
                "h-6 px-2 rounded-full text-[11px] border transition-colors",
                filter === f.id
                  ? "bg-[var(--primary)]/10 border-[var(--primary)]/40 text-[var(--primary)]"
                  : "border-[var(--border)] text-[var(--muted-foreground)] hover:bg-[var(--accent)] hover:text-[var(--foreground)]"
              )}
            >
              {f.label}
              <span className="ml-1 tabular-nums opacity-70">{counts[f.id]}</span>
            </button>
          ))}
        </div>
        {total > 0 && (
          <div className="relative mt-2">
            <Search
              size={12}
              className="absolute left-2 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search saved"
              aria-label="Search saved"
              className="h-7 pl-7 text-xs"
            />
          </div>
        )}
      </div>

      <div
        ref={listRef}
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-2 py-2 space-y-2"
      >
        {total === 0 ? (
          <TabEmptyState icon={Star}>
            Nothing saved yet. Save an answer or a code block from a message,
            bookmark a reply, pin an explanation, or write a{" "}
            <strong>New note</strong>.
          </TabEmptyState>
        ) : items.length === 0 ? (
          <div className="px-3 py-6 text-center text-xs text-[var(--muted-foreground)]">
            {query.trim()
              ? <>Nothing matches &ldquo;{query}&rdquo;</>
              : thisChat
                ? "Nothing saved from this chat here."
                : "Nothing here under this filter."}
          </div>
        ) : (
          <ul className="space-y-2" aria-label="Saved items">
            {items.map((item) => {
              const from = item.row.conversationId
                ? conversationsById.get(item.row.conversationId) ?? null
                : null
              const common = {
                item,
                from,
                mounted,
                canUse: !!conversation && canUseInChat(item),
                inChat: inChat.has(item.id),
                onUseInChat: () => toggleUseInChat(item),
                onDelete: () => setConfirmDelete(item),
              }
              if (item.type === "artifact") {
                return (
                  <ArtifactCard
                    key={item.id}
                    {...common}
                    artifact={item.row}
                    onOpen={() => setOpenArtifactId(item.id)}
                  />
                )
              }
              return noteKind(item.row) === "explained" ? (
                <ExplainedCard
                  key={item.id}
                  {...common}
                  note={item.row}
                  expanded={expanded.has(item.id)}
                  onToggle={() => toggleExpanded(item.id)}
                  onSendToEditor={() => sendNoteToEditor(item.row as Note)}
                />
              ) : (
                <NoteCard
                  key={item.id}
                  {...common}
                  note={item.row}
                  onSendToEditor={() => sendNoteToEditor(item.row as Note)}
                />
              )
            })}
          </ul>
        )}
      </div>

      <ArtifactPreviewDialog
        artifact={openArtifact}
        onClose={() => setOpenArtifactId(null)}
        useInChat={
          openArtifact && conversation && canUseInChat({ type: "artifact", id: openArtifact.id, row: openArtifact })
            ? {
                inChat: inChat.has(openArtifact.id),
                onToggle: () =>
                  toggleUseInChat({ type: "artifact", id: openArtifact.id, row: openArtifact }),
              }
            : undefined
        }
        onCopy={async (a) => {
          try {
            await copyText(a.content)
            toast.success("Copied")
          } catch {
            toast.error("Failed to copy")
          }
        }}
        onSendToEditor={(a) => void sendArtifactToEditor(a)}
        onTogglePin={(a) => togglePinArtifact(a.id)}
        onRename={(a, t) => updateArtifactTitle(a.id, t)}
        onDelete={(a) => {
          setOpenArtifactId(null)
          setConfirmDelete({ type: "artifact", id: a.id, row: a })
        }}
        onChangeContent={(a, content) => updateArtifactContent(a.id, content)}
      />
      <DeleteConfirmDialog
        open={confirmDelete !== null}
        onOpenChange={(open) => !open && setConfirmDelete(null)}
        title={
          confirmDelete?.type === "artifact"
            ? "Delete this artifact?"
            : "Delete this note?"
        }
        description={
          <>
            {confirmDelete && (
              <>
                &ldquo;{savedItemTitle(confirmDelete)}&rdquo;
                <br />
              </>
            )}
            Chats that use it stop getting it.{" "}
            <span className="font-medium text-[var(--foreground)]">
              This action cannot be undone.
            </span>
          </>
        }
        onConfirm={() => {
          if (!confirmDelete) return
          if (confirmDelete.type === "artifact") deleteArtifact(confirmDelete.id)
          else deleteNote(confirmDelete.id)
        }}
      />
    </div>
  )
}

// --- cards ------------------------------------------------------------------

interface CardProps {
  item: SavedItem
  from: Conversation | null
  mounted: boolean
  /** Use in chat is offered (a text item, a chat open). */
  canUse: boolean
  inChat: boolean
  onUseInChat: () => void
  onDelete: () => void
}

function Card({
  item,
  children,
  className,
}: {
  item: SavedItem
  children: React.ReactNode
  className?: string
}) {
  const kind = item.type === "artifact" ? "artifact" : noteKind(item.row)
  return (
    <li
      data-saved-id={item.id}
      data-saved-kind={kind}
      className={cn(
        "rounded-md border border-[var(--border)] bg-[var(--background)] px-2.5 py-2 space-y-1.5",
        className
      )}
    >
      {children}
    </li>
  )
}

/** "from <chat>" — jumps there (to the message when anchored). */
function FromChat({ item, from }: { item: SavedItem; from: Conversation | null }) {
  if (!item.row.conversationId) return null
  if (!from) {
    return <span className="italic truncate">from a deleted chat</span>
  }
  return (
    <button
      type="button"
      onClick={() => openSavedItemSource(from.id, item.row.messageId)}
      title={item.row.messageId ? "Open the chat at this message" : "Open the chat"}
      className="min-w-0 truncate hover:text-[var(--foreground)] hover:underline underline-offset-2"
    >
      from <span className="font-medium">{from.title || "Untitled chat"}</span>
    </button>
  )
}

function Footer({
  item,
  from,
  mounted,
  canUse,
  inChat,
  onUseInChat,
  onDelete,
  extra,
}: CardProps & { extra?: React.ReactNode }) {
  const created = new Date(item.row.createdAt)
  return (
    <div className="space-y-0.5 text-[10px] text-[var(--muted-foreground)] min-w-0">
      {/* When and where from, on its own line so a chat's name has room. */}
      <div className="flex items-center gap-1 min-w-0">
        {mounted && <span className="shrink-0">{format(created, "MMM d")}</span>}
        {mounted && item.row.conversationId && <span aria-hidden className="shrink-0">·</span>}
        <FromChat item={item} from={from} />
      </div>
      <div className="flex items-center justify-end gap-1 min-w-0">
        {canUse && (
          <button
            type="button"
            onClick={onUseInChat}
            aria-pressed={inChat}
            aria-label={inChat ? `Stop using ${savedItemTitle(item)} in this chat` : `Use ${savedItemTitle(item)} in chat`}
            title={
              inChat
                ? "In this chat's Sources. Click to stop using it here."
                : "Add to this chat's Sources: each message sends its latest version."
            }
            className={cn(
              "shrink-0 h-6 px-1.5 inline-flex items-center gap-1 rounded-md text-[10px] transition-colors",
              inChat
                ? "bg-[var(--primary)]/10 text-[var(--primary)]"
                : "hover:bg-[var(--accent)] hover:text-[var(--foreground)]"
            )}
          >
            {inChat ? <Check size={11} /> : <MessageSquarePlus size={11} />}
            {inChat ? "In this chat" : "Use in chat"}
          </button>
        )}
        {extra}
        <button
          type="button"
          onClick={onDelete}
          aria-label={`Delete ${savedItemTitle(item)}`}
          title="Delete"
          className="shrink-0 h-6 w-6 inline-flex items-center justify-center rounded-md hover:text-[var(--destructive)] hover:bg-[var(--destructive)]/10 transition-colors"
        >
          <Trash2 size={11} />
        </button>
      </div>
    </div>
  )
}

function ArtifactCard({
  artifact,
  onOpen,
  ...props
}: CardProps & { artifact: Artifact; onOpen: () => void }) {
  return (
    <Card item={props.item}>
      <button
        type="button"
        onClick={onOpen}
        aria-label={`Open ${artifact.title}`}
        className="w-full text-left flex items-start gap-2 rounded -mx-1 px-1 py-0.5 hover:bg-[var(--accent)] transition-colors"
      >
        <span className="mt-0.5 shrink-0 text-[var(--muted-foreground)]">
          {artifactKindIcon(artifact)}
        </span>
        <span className="flex-1 min-w-0">
          <span className="flex items-center gap-1.5">
            {artifact.pinned && <Pin size={10} className="text-amber-500 shrink-0" />}
            <span className="text-xs font-medium truncate">{artifact.title}</span>
          </span>
          <span className="mt-0.5 flex items-center gap-1 text-[10px] text-[var(--muted-foreground)]">
            <span className="px-1 rounded-sm bg-[var(--muted)]">
              {artifact.kind === "code" && artifact.language ? artifact.language : artifact.kind}
            </span>
            {(artifact.versions?.length ?? 0) > 0 && (
              <span>
                {artifact.versions!.length + 1} versions
              </span>
            )}
          </span>
        </span>
        <Eye size={12} className="mt-0.5 shrink-0 text-[var(--muted-foreground)]" aria-hidden />
      </button>
      <Footer {...props} />
    </Card>
  )
}

function useAnchor(note: Note): Message | null {
  return useStore((s) => {
    if (!note.messageId || !note.conversationId) return null
    const conv = s.conversations.find((c) => c.id === note.conversationId)
    return conv?.messages.find((m) => m.id === note.messageId) ?? null
  })
}

function messagePreview(content: string, max = 120): string {
  const trimmed = content.trim().replace(/\s+/g, " ")
  return trimmed.length <= max ? trimmed : trimmed.slice(0, max - 1) + "…"
}

function NoteCard({
  note,
  onSendToEditor,
  ...props
}: CardProps & { note: Note; onSendToEditor: () => void }) {
  const updateNoteBody = useStore((s) => s.updateNoteBody)
  const anchor = useAnchor(note)
  const isBookmark = note.messageId !== null
  return (
    <Card item={props.item} className={cn(isBookmark && "border-amber-500/40")}>
      {isBookmark && (
        <div className="flex items-start gap-1.5 text-[11px] text-[var(--muted-foreground)]">
          {anchor ? (
            <>
              <Bookmark size={11} fill="currentColor" className="text-amber-500 mt-0.5 shrink-0" />
              <span className="line-clamp-2">{messagePreview(anchor.content)}</span>
            </>
          ) : (
            <>
              <MessageSquare size={11} className="mt-0.5 shrink-0" />
              <span className="italic">Bookmarked message not on this device</span>
            </>
          )}
        </div>
      )}
      <Textarea
        value={note.body}
        onChange={(e) => updateNoteBody(note.id, e.target.value)}
        placeholder={isBookmark ? "Add commentary…" : "Write a note…"}
        aria-label="Note"
        className="min-h-[44px] text-xs resize-none border-none shadow-none p-1 focus-visible:ring-0"
      />
      <Footer
        {...props}
        extra={
          note.body.trim() ? (
            <SendToEditorButton onClick={onSendToEditor} />
          ) : undefined
        }
      />
    </Card>
  )
}

function SendToEditorButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Send to editor"
      title="Send to editor"
      className="shrink-0 h-6 w-6 inline-flex items-center justify-center rounded-md hover:bg-[var(--accent)] hover:text-[var(--foreground)] transition-colors"
    >
      <Send size={11} />
    </button>
  )
}

/**
 * An explained note (R8): collapsed, the explained passage; expanded, the
 * answer and its sources, editable like any note.
 */
function ExplainedCard({
  note,
  expanded,
  onToggle,
  onSendToEditor,
  ...props
}: CardProps & {
  note: Note
  expanded: boolean
  onToggle: () => void
  onSendToEditor: () => void
}) {
  const updateNoteBody = useStore((s) => s.updateNoteBody)
  const [editing, setEditing] = useState(false)
  const { selection, answer } = parseExplainedNote(note.body)
  const snippet = selection || answer
  return (
    <Card item={props.item} className="bg-[var(--card)]">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="w-full text-left flex items-start gap-1.5 rounded -mx-1 px-1 py-0.5 hover:bg-[var(--secondary)] transition-colors"
      >
        <span className="mt-0.5 shrink-0 text-[var(--muted-foreground)]">
          {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </span>
        <span className="flex-1 min-w-0">
          <span className="flex items-center gap-1 text-[10px] text-[var(--muted-foreground)]">
            <Lightbulb size={10} className="shrink-0 text-amber-500" />
            Explained
          </span>
          <span className="block text-xs italic line-clamp-2 leading-snug" title={snippet}>
            {selection ? <>&ldquo;{messagePreview(selection, 140)}&rdquo;</> : messagePreview(answer, 140)}
          </span>
        </span>
      </button>
      {expanded &&
        (editing ? (
          <Textarea
            value={note.body}
            onChange={(e) => updateNoteBody(note.id, e.target.value)}
            aria-label="Explanation"
            autoFocus
            className="min-h-[120px] text-xs font-mono"
          />
        ) : (
          <div className="border-t border-[var(--border)] pt-1.5">
            <MarkdownPreview
              content={answer || note.body}
              className="markdown-chat-bubble text-[12px] p-0 overflow-visible"
            />
          </div>
        ))}
      <Footer
        {...props}
        extra={
          <>
            {expanded && (
              <button
                type="button"
                onClick={() => setEditing((v) => !v)}
                aria-pressed={editing}
                aria-label={editing ? "Done editing" : "Edit explanation"}
                title={editing ? "Done" : "Edit"}
                className="shrink-0 h-6 w-6 inline-flex items-center justify-center rounded-md hover:bg-[var(--accent)] hover:text-[var(--foreground)] transition-colors"
              >
                {editing ? <Check size={11} /> : <Pencil size={11} />}
              </button>
            )}
            <SendToEditorButton onClick={onSendToEditor} />
          </>
        }
      />
    </Card>
  )
}

/** The rail's Saved badge: how many items the workspace has kept. */
export function useSavedCount(): number {
  return useWorkspaceArtifacts().length + useWorkspaceNotes().length
}
