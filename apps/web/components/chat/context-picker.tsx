"use client"
import "client-only"

/**
 * Categorized context manager that sits to the left of the chat
 * textarea. Replaces the old `+` attach button. One small trigger
 * button → a popover with sections per attached-context kind, each
 * section listing current items + an "Add" affordance that flips the
 * right rail to the matching tab.
 *
 * Tools (the built-in tool switches, still `skill` ids in code) get a
 * different × semantic from everything else: clicking × mutes the tool
 * for the *next send only*, not permanently. The permanent on/off lives
 * in the right-rail Tools tab. The user skills (SKILL.md) that are on are
 * listed under Skills, managed in the Skills tab. The mute state
 * is owned by the chat panel (it has to survive across sends) and
 * passed in as `mutedSkillIds` + `onToggleMute`.
 */

import { useEffect, useRef } from "react"
import {
  FileText,
  Image as ImageIcon,
  Lock,
  Paperclip,
  Pause,
  Plus,
  Search,
  Server,
  Sparkles,
  Star,
  X,
  Bookmark as BookmarkIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/shared/utils"
import { useStore } from "@/client/hooks/use-store"
import { useShallow } from "zustand/react/shallow"
import type { ResourcesSidebarTab } from "@/client/hooks/store/slices/ui"
import {
  useAttachedContext,
  type AttachedBookmark,
  type AttachedFile,
  type AttachedMcpResource,
  type AttachedSavedItem,
  type AttachedSkill,
} from "@/client/hooks/use-attached-context"
import { openSavedTab } from "@/client/saved/open-saved"
import type { SkillId } from "@/shared/skills/types"

export interface ContextPickerProps {
  /** Open state — lifted to the chat panel so the inline preview's
   *  `+N` overflow chip can trigger the popover. */
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Set of skill ids the user has muted for the *next* send. Owned by
   *  the chat panel. */
  mutedSkillIds: Set<SkillId>
  /** Toggle a skill's mute-for-next-send flag. */
  onToggleMute: (skillId: SkillId) => void
  /** Open the hidden file input from the chat panel. Used by the
   *  picker's "Add file" action so the same upload path is reused. */
  onPickFile: () => void
}

export function ContextPicker({
  open,
  onOpenChange,
  mutedSkillIds,
  onToggleMute,
  onPickFile,
}: ContextPickerProps) {
  const ctx = useAttachedContext()

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          className="ml-2 rounded-full relative transition-transform hover:scale-110 active:scale-95"
          aria-label={
            ctx.totalCount === 0
              ? "Attach context"
              : `Context — ${ctx.totalCount} attached`
          }
          title={
            ctx.totalCount === 0
              ? "Attach context"
              : `${ctx.totalCount} attached`
          }
        >
          <Paperclip size={18} />
          {ctx.totalCount > 0 && (
            <span
              aria-hidden
              className={cn(
                "absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full",
                "bg-[var(--primary)] text-[var(--primary-foreground)]",
                "text-[10px] font-medium leading-none tabular-nums",
                "inline-flex items-center justify-center"
              )}
            >
              {ctx.totalCount}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        side="top"
        align="start"
        className="w-80 max-h-[60vh] overflow-y-auto p-0"
      >
        <PickerBody
          ctx={ctx}
          mutedSkillIds={mutedSkillIds}
          onToggleMute={onToggleMute}
          onPickFile={onPickFile}
          onClose={() => onOpenChange(false)}
        />
      </PopoverContent>
    </Popover>
  )
}

function PickerBody({
  ctx,
  mutedSkillIds,
  onToggleMute,
  onPickFile,
  onClose,
}: {
  ctx: ReturnType<typeof useAttachedContext>
  mutedSkillIds: Set<SkillId>
  onToggleMute: (skillId: SkillId) => void
  onPickFile: () => void
  onClose: () => void
}) {
  const setActiveView = useStore((s) => s.setActiveView)
  const setResourcesSidebarOpen = useStore(
    (s) => s.setResourcesSidebarOpen
  )
  const setResourcesSidebarTab = useStore(
    (s) => s.setResourcesSidebarTab
  )
  const toggleConversationFileSelection = useStore(
    (s) => s.toggleConversationFileSelection
  )
  const removeConversationFile = useStore((s) => s.removeConversationFile)
  const activeConversationId = useStore((s) => s.activeConversationId)
  const setConversationFileRetrievalMode = useStore(
    (s) => s.setConversationFileRetrievalMode
  )
  const fileRetrievalModes = useStore((s) => {
    const id = s.activeConversationId
    if (!id) return undefined
    return s.conversations.find((c) => c.id === id)?.fileRetrievalModes
  })
  const toggleConversationUrlBookmarkSelection = useStore(
    (s) => s.toggleConversationUrlBookmarkSelection
  )
  const toggleConversationMcpResourceSelection = useStore(
    (s) => s.toggleConversationMcpResourceSelection
  )
  // The workspace's user skills that are on (their instructions join the
  // system prompt); on/off lives in the Skills tab.
  const userSkillsOn = useStore(
    useShallow((s) =>
      s.userSkills.filter(
        (k) => k.workspaceId === s.activeWorkspaceId && k.enabled && !k.deletedAt
      )
    )
  )
  const toggleSavedItemInChat = useStore((s) => s.toggleSavedItemInChat)

  // Jump to a right-rail tab — open the rail if it isn't already and
  // switch tab. The chat view stays active so the user can keep
  // typing; they just see the rail change behind the popover.
  const jumpToTab = (tab: ResourcesSidebarTab) => {
    setActiveView("chat")
    setResourcesSidebarOpen(true)
    setResourcesSidebarTab(tab)
    onClose()
  }

  // Tab/Backspace navigation across rows. Refs keep the ordered list of
  // focusable detach buttons so Backspace from a focused row fires its
  // own click.
  const rootRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const root = rootRef.current
    if (!root) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Backspace") return
      const active = document.activeElement
      if (!(active instanceof HTMLElement) || !root.contains(active)) return
      const btn = active.closest("[data-detach]") as HTMLButtonElement | null
      if (btn) {
        e.preventDefault()
        btn.click()
      }
    }
    root.addEventListener("keydown", onKey)
    return () => root.removeEventListener("keydown", onKey)
  }, [])

  return (
    <div ref={rootRef} className="py-1">
      {/* Tools — the built-in ones on in this chat */}
      <Section
        title="Tools"
        emptyHint={ctx.skills.length === 0 ? "none enabled" : undefined}
      >
        {ctx.skills.map((s) => (
          <SkillRow
            key={s.id}
            skill={s}
            muted={mutedSkillIds.has(s.id)}
            onToggleMute={() => onToggleMute(s.id)}
          />
        ))}
        <AddRow onClick={() => jumpToTab("tools")} label="Manage tools" />
      </Section>

      <Divider />

      {/* Skills — standing instructions (SKILL.md) on in this workspace */}
      <Section
        title="Skills"
        emptyHint={userSkillsOn.length === 0 ? "none on" : undefined}
      >
        {userSkillsOn.map((k) => (
          <li key={k.id}>
            <div className="flex items-center gap-2 rounded-md px-1.5 py-1">
              <Sparkles size={14} className="shrink-0 text-[var(--foreground)]" />
              <span className="text-xs flex-1 min-w-0 truncate">{k.name}</span>
            </div>
          </li>
        ))}
        <AddRow onClick={() => jumpToTab("skills")} label="Manage skills" />
      </Section>

      <Divider />

      {/* Files: workspace + conversation merged for compactness, but
          differentiated visually so the user knows which lane each is in. */}
      <Section
        title="Files"
        emptyHint={
          ctx.workspaceFiles.length === 0 && ctx.conversationFiles.length === 0
            ? "none attached"
            : undefined
        }
      >
        {ctx.workspaceFiles.map((f) => (
          <FileRow
            key={f.id}
            file={f}
            mode={fileRetrievalModes?.[f.id] ?? "inline"}
            onToggleMode={() => {
              if (!activeConversationId) return
              const next: "rag" | null =
                (fileRetrievalModes?.[f.id] ?? "inline") === "rag"
                  ? null
                  : "rag"
              setConversationFileRetrievalMode(activeConversationId, f.id, next)
            }}
            onDetach={() => toggleConversationFileSelection(f.id)}
          />
        ))}
        {ctx.conversationFiles.map((f) => (
          <FileRow
            key={f.id}
            file={f}
            mode={fileRetrievalModes?.[f.id] ?? "inline"}
            onToggleMode={() => {
              if (!activeConversationId) return
              const next: "rag" | null =
                (fileRetrievalModes?.[f.id] ?? "inline") === "rag"
                  ? null
                  : "rag"
              setConversationFileRetrievalMode(activeConversationId, f.id, next)
            }}
            onDetach={() => {
              if (activeConversationId)
                removeConversationFile(activeConversationId, f.id)
            }}
          />
        ))}
        <AddRow onClick={onPickFile} label="Upload file" />
        <AddRow
          onClick={() => jumpToTab("sources")}
          label="Browse sources"
        />
      </Section>

      <Divider />

      {/* URL bookmarks — "web pages" in the Sources tab */}
      <Section
        title="Web pages"
        emptyHint={ctx.bookmarks.length === 0 ? "none attached" : undefined}
      >
        {ctx.bookmarks.map((b) => (
          <BookmarkRow
            key={b.id}
            bookmark={b}
            onDetach={() => toggleConversationUrlBookmarkSelection(b.id)}
          />
        ))}
        <AddRow onClick={() => jumpToTab("sources")} label="Add web page" />
      </Section>

      {ctx.mcpResources.length > 0 || true ? (
        <>
          <Divider />
          {/* MCP resources */}
          <Section
            title="MCP resources"
            emptyHint={
              ctx.mcpResources.length === 0 ? "none attached" : undefined
            }
          >
            {ctx.mcpResources.map((r) => (
              <McpRow
                key={r.id}
                resource={r}
                onDetach={() => toggleConversationMcpResourceSelection(r.id)}
              />
            ))}
            <AddRow
              onClick={() => jumpToTab("sources")}
              label="Add MCP resource"
            />
          </Section>
        </>
      ) : null}

      <Divider />
      {/* Saved items in use (Use in chat) — untick here, as in Sources. */}
      <Section
        title="From Saved"
        emptyHint={ctx.savedItems.length === 0 ? "none in use" : undefined}
      >
        {ctx.savedItems.map((item) => (
          <SavedRow
            key={item.id}
            item={item}
            onDetach={() => {
              if (activeConversationId) toggleSavedItemInChat(activeConversationId, item.id)
            }}
          />
        ))}
        <AddRow
          onClick={() => {
            setActiveView("chat")
            openSavedTab()
            onClose()
          }}
          label="Browse saved"
        />
      </Section>
    </div>
  )
}

function Section({
  title,
  emptyHint,
  children,
}: {
  title: string
  /** When set, rendered inline next to the title (no own row). Caller
   *  passes this when the section has no items, so the picker collapses
   *  the empty state into a single header line. */
  emptyHint?: string
  children: React.ReactNode
}) {
  return (
    <div className="px-2">
      <p className="px-1.5 pt-0.5 pb-px text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium flex items-baseline gap-2">
        <span>{title}</span>
        {emptyHint && (
          <span className="text-[10px] normal-case tracking-normal italic font-normal text-[var(--muted-foreground)]/70">
            {emptyHint}
          </span>
        )}
      </p>
      <ul>{children}</ul>
    </div>
  )
}

function Divider() {
  return <div className="my-1 h-px bg-[var(--border)] mx-2" />
}

function SkillRow({
  skill,
  muted,
  onToggleMute,
}: {
  skill: AttachedSkill
  muted: boolean
  onToggleMute: () => void
}) {
  const Icon = skill.icon
  return (
    <li>
      <div
        className={cn(
          "group/row flex items-center gap-2 rounded-md px-1.5 py-1",
          "hover:bg-[var(--accent)] transition-colors",
          muted && "opacity-60"
        )}
      >
        <Icon
          size={14}
          className={cn(
            "shrink-0",
            muted ? "text-[var(--muted-foreground)]" : "text-[var(--foreground)]"
          )}
        />
        <span
          className={cn(
            "text-xs flex-1 min-w-0 truncate",
            muted && "line-through"
          )}
        >
          {skill.name}
        </span>
        {muted && (
          <span className="text-[10px] text-[var(--muted-foreground)] italic">
            paused
          </span>
        )}
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              data-detach
              onClick={onToggleMute}
              aria-label={
                muted ? `Resume ${skill.name}` : `Pause ${skill.name} for next send`
              }
              className={cn(
                "shrink-0 size-5 inline-flex items-center justify-center rounded",
                "text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--background)]",
                "opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100",
                "transition-opacity focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)]"
              )}
            >
              {muted ? <Plus size={12} /> : <Pause size={12} />}
            </button>
          </TooltipTrigger>
          <TooltipContent side="left" className="max-w-[200px]">
            {muted
              ? "Resume this skill for the next send."
              : "Pause this skill for the next send only. Restored automatically afterwards."}
          </TooltipContent>
        </Tooltip>
      </div>
    </li>
  )
}

function FileRow({
  file,
  mode,
  onToggleMode,
  onDetach,
}: {
  file: AttachedFile
  /** Current retrieval mode for this attachment. */
  mode: "inline" | "rag"
  /** Cycle inline ↔ rag. */
  onToggleMode: () => void
  onDetach: () => void
}) {
  const isPrivate = file.kind === "conversationFile"
  const isImage = file.type.startsWith("image/")
  // Image attachments don't go through the text-extraction +
  // searchFiles path (they ride as data URLs on the user turn), so
  // the rag/inline toggle is meaningless for them. Hide the control.
  const showModeToggle = !isImage
  const isRag = mode === "rag"
  return (
    <li>
      <div
        className={cn(
          "group/row flex items-center gap-2 rounded-md px-1.5 py-1",
          "hover:bg-[var(--accent)] transition-colors"
        )}
      >
        {isImage ? (
          <ImageIcon
            size={14}
            className="shrink-0 text-[var(--muted-foreground)]"
          />
        ) : (
          <FileText
            size={14}
            className="shrink-0 text-[var(--muted-foreground)]"
          />
        )}
        <span className="text-xs flex-1 min-w-0 truncate">{file.name}</span>
        {isPrivate && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Lock
                size={10}
                className="shrink-0 text-[var(--muted-foreground)]"
                aria-label="Only this chat"
              />
            </TooltipTrigger>
            <TooltipContent side="left">Only this chat</TooltipContent>
          </Tooltip>
        )}
        {showModeToggle && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={onToggleMode}
                aria-label={
                  isRag
                    ? `Switch to full-context for ${file.name}`
                    : `Switch to searchable-only for ${file.name}`
                }
                aria-pressed={isRag}
                className={cn(
                  "shrink-0 inline-flex items-center justify-center",
                  "h-5 w-5 rounded transition-colors",
                  "text-[var(--muted-foreground)] hover:text-[var(--foreground)]",
                  isRag &&
                    "bg-[var(--primary)]/10 text-[var(--primary)] hover:text-[var(--primary)]",
                )}
              >
                <Search size={12} />
              </button>
            </TooltipTrigger>
            <TooltipContent side="left" className="max-w-[220px]">
              {isRag
                ? "Searchable only — file is not inlined; the model uses the searchFiles skill to retrieve sections. Click to switch to full context."
                : "Full context — file content is inlined into the prompt. Click to switch to searchable-only (skip inlining; rely on searchFiles)."}
            </TooltipContent>
          </Tooltip>
        )}
        <DetachButton onClick={onDetach} label={`Detach ${file.name}`} />
      </div>
    </li>
  )
}

function BookmarkRow({
  bookmark,
  onDetach,
}: {
  bookmark: AttachedBookmark
  onDetach: () => void
}) {
  return (
    <li>
      <div
        className={cn(
          "group/row flex items-center gap-2 rounded-md px-1.5 py-1",
          "hover:bg-[var(--accent)] transition-colors"
        )}
      >
        <BookmarkIcon size={14} className="shrink-0 text-[var(--muted-foreground)]" />
        <span className="text-xs flex-1 min-w-0 truncate" title={bookmark.url}>
          {bookmark.title}
        </span>
        <DetachButton onClick={onDetach} label={`Detach ${bookmark.title}`} />
      </div>
    </li>
  )
}

function McpRow({
  resource,
  onDetach,
}: {
  resource: AttachedMcpResource
  onDetach: () => void
}) {
  return (
    <li>
      <div
        className={cn(
          "group/row flex items-center gap-2 rounded-md px-1.5 py-1",
          "hover:bg-[var(--accent)] transition-colors"
        )}
      >
        <Server size={14} className="shrink-0 text-[var(--muted-foreground)]" />
        <span
          className="text-xs flex-1 min-w-0 truncate"
          title={resource.serverName}
        >
          {resource.name}
        </span>
        <DetachButton onClick={onDetach} label={`Detach ${resource.name}`} />
      </div>
    </li>
  )
}

function SavedRow({
  item,
  onDetach,
}: {
  item: AttachedSavedItem
  onDetach: () => void
}) {
  return (
    <li>
      <div
        className={cn(
          "group/row flex items-center gap-2 rounded-md px-1.5 py-1",
          "hover:bg-[var(--accent)] transition-colors"
        )}
      >
        <Star size={14} className="shrink-0 text-[var(--muted-foreground)]" />
        <span className="text-xs flex-1 min-w-0 truncate" title="From Saved">
          {item.title}
        </span>
        <DetachButton onClick={onDetach} label={`Untick ${item.title}`} />
      </div>
    </li>
  )
}

function DetachButton({
  onClick,
  label,
}: {
  onClick: () => void
  label: string
}) {
  return (
    <button
      type="button"
      data-detach
      onClick={onClick}
      aria-label={label}
      className={cn(
        "shrink-0 size-5 inline-flex items-center justify-center rounded",
        "text-[var(--muted-foreground)] hover:text-[var(--destructive)] hover:bg-[var(--background)]",
        "opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100",
        "transition-opacity focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)]"
      )}
    >
      <X size={12} />
    </button>
  )
}

function AddRow({
  onClick,
  label,
}: {
  onClick: () => void
  label: string
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className={cn(
          "w-full flex items-center gap-2 rounded-md px-1.5 py-1 text-left",
          "text-[11px] text-[var(--muted-foreground)]",
          "hover:bg-[var(--accent)] hover:text-[var(--foreground)] transition-colors",
          "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)]"
        )}
      >
        <Plus size={12} className="shrink-0" />
        <span>{label}</span>
      </button>
    </li>
  )
}
