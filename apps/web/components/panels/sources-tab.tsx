"use client"

import { useCallback, useMemo, useRef, useState } from "react"
import { format, formatDistanceToNow } from "date-fns"
import {
  Check,
  ExternalLink,
  Eye,
  FileText,
  FolderOpen,
  Globe,
  Inbox,
  Lock,
  Plug,
  RefreshCw,
  Search,
  Star,
  Upload,
  X,
} from "lucide-react"
import { toast } from "sonner"

import { Input } from "@/components/ui/input"
import { TabEmptyState } from "@/components/panels/tab-empty-state"
import { FileRowMeta } from "@/components/panels/file-row-meta"
import { AddWebPageDialog } from "@/components/panels/add-web-page-dialog"
import { McpResourcePickerDialog } from "@/components/panels/mcp-resource-picker-dialog"
import {
  openCsvViewer,
  openDocxViewer,
  openImageViewer,
  openPdf,
  openTextViewer,
  openUrlPreview,
} from "@/components/right-panel-slot"
import {
  useStore,
  useActiveConversation,
  useConversationPrivateFiles,
  useConversationPrivateMcpResources,
  useConversationPrivateUrlBookmarks,
  useConversationSelectedFileIds,
  useConversationSelectedMcpResourceIds,
  useConversationSelectedUrlBookmarkIds,
  useWorkspaceMcpResources,
  useWorkspaceMcpServers,
  useWorkspaceResources,
  useWorkspaceUrlBookmarks,
} from "@/client/hooks/use-store"
import { useWorkspaceFileUpload } from "@/client/hooks/use-workspace-file-upload"
import { openSavedTab } from "@/client/saved/open-saved"
import { linkedSavedItems, savedItemTitle, type LinkedSavedItem, type SavedItem } from "@/shared/saved-items"
import { artifactKindIcon } from "@/components/panels/artifact-preview-dialog"
import { useMounted } from "@/client/hooks/use-mounted"
import { apiClient } from "@/client/api-client"
import { formatFileSize, getFileIcon } from "@/client/file-utils"
import { getFileImageDataUrl } from "@/client/files/blob-fields"
import {
  SOURCE_KIND_LABEL,
  sourceItemCount,
  sourceItems,
  type SourceItem,
  type SourceKind,
} from "@/client/chat/source-items"
import { ALLOWED_EXTENSIONS } from "@/shared/upload-config"
import { cn, stripUrlScheme } from "@/shared/utils"
import type { McpResource, McpServer, UploadedFile, UrlBookmark } from "@/shared/types"

/** The tab's one-line explanation (docs/PLAN-right-rail.md R6). */
export const SOURCES_EXPLANATION = "Ticked items are read by the AI in this chat."

/**
 * The right rail's **Sources** tab (docs/PLAN-right-rail.md R1, wave 1):
 * files, web pages and MCP resources in one place, with one job — choose
 * what the AI reads in this chat.
 *
 * Workspace items are ticked on or off for the conversation, on the same
 * fields as before (`selectedFileIds`, `selectedUrlBookmarkIds`,
 * `selectedMcpResourceIds`). Items that belong to this chat only (the
 * conversation-private lanes, D1) carry a "this chat" label and are always
 * read; their × removes them from the chat. What a turn sends is
 * unchanged (`context-sources.ts`, `build-attachments.ts`).
 *
 * Saved items this chat uses (**Use in chat** in the Saved tab, R7, wave
 * 2) are rows "from Saved": ticked when added, untickable, and × removes
 * the link — never the saved item. A ticked one's latest text goes with
 * each turn (`runAttachmentsFor`'s `savedItems`).
 */
export function SourcesTab() {
  const activeWorkspaceId = useStore((s) => s.activeWorkspaceId)
  const activeConversationId = useStore((s) => s.activeConversationId)
  const setActiveView = useStore((s) => s.setActiveView)
  const mounted = useMounted()

  // --- the lanes ---
  const workspaceFiles = useWorkspaceResources()
  const chatFiles = useConversationPrivateFiles()
  const tickedFiles = useConversationSelectedFileIds()
  const workspacePages = useWorkspaceUrlBookmarks()
  const chatPages = useConversationPrivateUrlBookmarks()
  const tickedPages = useConversationSelectedUrlBookmarkIds()
  const workspaceResources = useWorkspaceMcpResources()
  const chatResources = useConversationPrivateMcpResources()
  const tickedResources = useConversationSelectedMcpResourceIds()
  const servers = useWorkspaceMcpServers()
  const allServers = useStore((s) => s.mcpServers)
  const bindings = useStore((s) => s.mcpResourceBindings)
  const savedLinks = useConversationSavedLinks()

  // --- actions ---
  const toggleFile = useStore((s) => s.toggleConversationFileSelection)
  const removeChatFile = useStore((s) => s.removeConversationFile)
  const togglePage = useStore((s) => s.toggleConversationUrlBookmarkSelection)
  const addUrlBookmark = useStore((s) => s.addUrlBookmark)
  const updateUrlBookmark = useStore((s) => s.updateUrlBookmark)
  const removeUrlBookmark = useStore((s) => s.removeUrlBookmark)
  const removeChatPage = useStore((s) => s.removeConversationUrlBookmark)
  const toggleResource = useStore((s) => s.toggleConversationMcpResourceSelection)
  const upsertMcpResource = useStore((s) => s.upsertMcpResource)
  const addMcpResourceBinding = useStore((s) => s.addMcpResourceBinding)
  const removeMcpResourceBinding = useStore((s) => s.removeMcpResourceBinding)
  const removeChatResource = useStore((s) => s.removeConversationMcpResource)
  const toggleSavedInChat = useStore((s) => s.toggleSavedItemInChat)
  const removeSavedFromChat = useStore((s) => s.removeSavedItemFromChat)
  const { upload, error } = useWorkspaceFileUpload()

  const fileInputRef = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState("")
  const [addPageOpen, setAddPageOpen] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [refreshingId, setRefreshingId] = useState<string | null>(null)

  const serverNames = useMemo(
    () => new Map(allServers.map((s) => [s.id, s.name])),
    [allServers]
  )
  const bindingByResourceId = useMemo(() => {
    const m = new Map<string, string>()
    for (const b of bindings) {
      if (b.workspaceId === activeWorkspaceId) m.set(b.resourceId, b.id)
    }
    return m
  }, [bindings, activeWorkspaceId])

  const lanes = {
    files: { workspace: workspaceFiles, chat: chatFiles, ticked: tickedFiles },
    webPages: { workspace: workspacePages, chat: chatPages, ticked: tickedPages },
    mcpResources: {
      workspace: workspaceResources,
      chat: chatResources,
      ticked: tickedResources,
    },
  }
  const all = sourceItems({ ...lanes, saved: savedLinks, serverNames })
  const shown = sourceItems({ ...lanes, saved: savedLinks, serverNames, query })
  const total = sourceItemCount(all)
  const tickedCount = [...all.files, ...all.webPages, ...all.mcpResources, ...all.saved].filter(
    (i) => i.ticked
  ).length

  const handleAddPage = useCallback(
    async (url: string) => {
      const result = await apiClient.url.fetch(url)
      if (!result.ok) {
        toast.error(result.error.message ?? "Failed to fetch URL", {
          description: result.error.code,
        })
        return
      }
      const page = addUrlBookmark({
        workspaceId: activeWorkspaceId,
        url: result.bookmark.url,
        title: result.bookmark.title,
        content: result.bookmark.content,
        contentTruncated: result.bookmark.contentTruncated,
        contentHash: result.bookmark.contentHash,
        description: result.bookmark.description,
        faviconUrl: result.bookmark.faviconUrl,
      })
      togglePage(page.id)
      const truncatedNote = result.bookmark.contentTruncated
        ? " (truncated at 200 KB)"
        : ""
      toast.success(`Added "${page.title}"`, {
        description: `${result.bookmark.content.length.toLocaleString()} chars${truncatedNote}`,
      })
      setAddPageOpen(false)
    },
    [activeWorkspaceId, addUrlBookmark, togglePage]
  )

  const handleRefreshPage = useCallback(
    async (page: UrlBookmark) => {
      setRefreshingId(page.id)
      try {
        const result = await apiClient.url.fetch(page.url)
        if (!result.ok) {
          toast.error(result.error.message ?? "Refresh failed", {
            description: result.error.code,
          })
          return
        }
        const changed = result.bookmark.contentHash !== page.contentHash
        updateUrlBookmark(page.id, {
          title: result.bookmark.title,
          content: result.bookmark.content,
          contentTruncated: result.bookmark.contentTruncated,
          contentHash: result.bookmark.contentHash,
          description: result.bookmark.description,
          faviconUrl: result.bookmark.faviconUrl,
        })
        toast.success(
          changed
            ? `Refreshed "${page.title}" — content updated`
            : `Refreshed "${page.title}" — no changes`
        )
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Refresh failed")
      } finally {
        setRefreshingId(null)
      }
    },
    [updateUrlBookmark]
  )

  const handlePickedResource = (pick: {
    server: McpServer
    uri: string
    name: string
    description?: string
    mimeType?: string
  }) => {
    const resource = upsertMcpResource({
      workspaceId: activeWorkspaceId,
      serverId: pick.server.id,
      uri: pick.uri,
      name: pick.name,
      description: pick.description,
      mimeType: pick.mimeType,
    })
    addMcpResourceBinding(activeWorkspaceId, resource.id)
    setPickerOpen(false)
  }

  const noServers = servers.length === 0
  const nothingMatches =
    total > 0 && sourceItemCount(shown) === 0 && query.trim() !== ""

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* The tab's one job, then the three ways to add a source. */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 border-b border-[var(--border)]">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-xs font-medium text-[var(--foreground)]">Sources</h2>
          {total > 0 && (
            <span className="text-[10px] text-[var(--muted-foreground)] tabular-nums shrink-0">
              {tickedCount} of {total} ticked
            </span>
          )}
        </div>
        <p className="mt-0.5 text-[11px] text-[var(--muted-foreground)]">
          {SOURCES_EXPLANATION}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ALLOWED_EXTENSIONS.join(",")}
            className="hidden"
            onChange={(e) => {
              upload(e.target.files)
              if (fileInputRef.current) fileInputRef.current.value = ""
            }}
          />
          <AddButton
            Icon={Upload}
            label="Upload file"
            title="Upload files to the workspace, ticked for this chat"
            onClick={() => fileInputRef.current?.click()}
          />
          <AddButton
            Icon={Globe}
            label="Add web page"
            title="Fetch a web page into the workspace, ticked for this chat"
            onClick={() => setAddPageOpen(true)}
          />
          <AddButton
            Icon={Plug}
            label="Add from MCP…"
            title={
              noServers
                ? "Connect an MCP server in workspace settings first."
                : "Add a resource from a connected MCP server"
            }
            disabled={noServers}
            onClick={() => setPickerOpen(true)}
          />
        </div>
      </div>

      {total > 0 && (
        <div className="shrink-0 px-3 py-2 border-b border-[var(--border)]">
          <div className="relative">
            <Search
              size={12}
              className="absolute left-2 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search sources"
              aria-label="Search sources"
              className="h-7 pl-7 text-xs"
            />
          </div>
        </div>
      )}

      <div className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-2 py-2">
        {total === 0 ? (
          <TabEmptyState icon={Inbox}>
            Nothing here yet. Upload a file, add a web page or pick an MCP
            resource, and tick what the AI should read.
          </TabEmptyState>
        ) : nothingMatches ? (
          <div className="px-3 py-6 text-center text-xs text-[var(--muted-foreground)]">
            Nothing matches &ldquo;{query}&rdquo;
          </div>
        ) : (
          <div className="space-y-3">
            <SourceSection title="Files" Icon={FolderOpen} items={shown.files}>
              {shown.files.map((item) => (
                <FileSourceRow
                  key={item.row.id}
                  item={item}
                  mounted={mounted}
                  onToggle={() => toggleFile(item.row.id)}
                  onRemove={() => {
                    if (activeConversationId) removeChatFile(activeConversationId, item.row.id)
                  }}
                />
              ))}
            </SourceSection>
            <SourceSection title="Web pages" Icon={Globe} items={shown.webPages}>
              {shown.webPages.map((item) => (
                <WebPageSourceRow
                  key={item.row.id}
                  item={item}
                  refreshing={refreshingId === item.row.id}
                  onToggle={() => togglePage(item.row.id)}
                  onRefresh={() => void handleRefreshPage(item.row)}
                  onRemove={() => {
                    if (item.lane === "workspace") removeUrlBookmark(item.row.id)
                    else if (activeConversationId)
                      removeChatPage(activeConversationId, item.row.id)
                  }}
                />
              ))}
            </SourceSection>
            <SourceSection
              title="MCP resources"
              Icon={Plug}
              items={shown.mcpResources}
            >
              {shown.mcpResources.map((item) => (
                <McpSourceRow
                  key={item.row.id}
                  item={item}
                  serverName={serverNames.get(item.row.serverId)}
                  onToggle={() => toggleResource(item.row.id)}
                  onRemove={() => {
                    if (item.lane === "workspace") {
                      const bindingId = bindingByResourceId.get(item.row.id)
                      if (bindingId) removeMcpResourceBinding(bindingId)
                    } else if (activeConversationId) {
                      removeChatResource(activeConversationId, item.row.id)
                    }
                  }}
                />
              ))}
            </SourceSection>
            <SourceSection title="From Saved" Icon={Star} items={shown.saved}>
              {shown.saved.map((item) => (
                <SavedSourceRow
                  key={item.row.id}
                  item={item}
                  onToggle={() => {
                    if (activeConversationId) toggleSavedInChat(activeConversationId, item.row.id)
                  }}
                  onRemove={() => {
                    if (activeConversationId) removeSavedFromChat(activeConversationId, item.row.id)
                  }}
                />
              ))}
            </SourceSection>
          </div>
        )}

        {error && (
          <div className="mt-2 px-2 text-[11px] text-red-500" role="alert">
            {error}
          </div>
        )}
      </div>

      <div className="shrink-0 px-3 py-2 border-t border-[var(--border)]">
        <button
          type="button"
          onClick={() => setActiveView("resources")}
          className="text-[11px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
        >
          Manage workspace files →
        </button>
      </div>

      <AddWebPageDialog
        open={addPageOpen}
        onOpenChange={setAddPageOpen}
        onAdd={handleAddPage}
      />
      <McpResourcePickerDialog
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        servers={servers}
        onPick={handlePickedResource}
      />
    </div>
  )
}

function AddButton({
  Icon,
  label,
  title,
  disabled,
  onClick,
}: {
  Icon: React.ComponentType<{ size?: number; className?: string }>
  label: string
  title: string
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={cn(
        "h-6 px-2 inline-flex items-center gap-1 rounded-md border border-[var(--border)] text-[11px] transition-colors",
        disabled
          ? "text-[var(--muted-foreground)]/50 cursor-not-allowed"
          : "text-[var(--muted-foreground)] hover:bg-[var(--accent)] hover:text-[var(--foreground)]"
      )}
    >
      <Icon size={11} className="shrink-0" />
      {label}
    </button>
  )
}

function SourceSection({
  title,
  Icon,
  items,
  children,
}: {
  title: string
  Icon: React.ComponentType<{ size?: number; className?: string }>
  items: readonly SourceItem<unknown>[]
  children: React.ReactNode
}) {
  if (items.length === 0) return null
  return (
    <section role="group" aria-label={title}>
      <h3 className="px-1.5 pb-1 flex items-center gap-1.5 text-[10px] uppercase tracking-wide font-medium text-[var(--muted-foreground)]">
        <Icon size={10} className="shrink-0" />
        {title}
        <span className="tabular-nums normal-case">{items.length}</span>
      </h3>
      <ul className="space-y-0.5">{children}</ul>
    </section>
  )
}

/** "file" / "web page" / "MCP resource", plus "this chat" on a private item. */
function SourceLabels({ kind, lane }: { kind: SourceKind; lane: SourceItem<unknown>["lane"] }) {
  if (kind === "saved") {
    return (
      <span
        data-source-kind={kind}
        title="A saved item used in this chat. Each message sends its latest version."
        className="shrink-0 inline-flex items-center gap-0.5 px-1 rounded-sm bg-amber-500/10 text-[9px] leading-[14px] text-amber-600 dark:text-amber-400"
      >
        <Star size={8} aria-hidden />
        {SOURCE_KIND_LABEL[kind]}
      </span>
    )
  }
  return (
    <>
      <span
        data-source-kind={kind}
        className="shrink-0 px-1 rounded-sm bg-[var(--muted)] text-[9px] leading-[14px] text-[var(--muted-foreground)]"
      >
        {SOURCE_KIND_LABEL[kind]}
      </span>
      {lane === "chat" && (
        <span
          title="Belongs to this chat only. It's always read here; remove it to stop."
          className="shrink-0 inline-flex items-center gap-0.5 px-1 rounded-sm bg-[var(--primary)]/10 text-[9px] leading-[14px] text-[var(--primary)]"
        >
          <Lock size={8} aria-hidden />
          this chat
        </span>
      )}
    </>
  )
}

/**
 * One source row: the tick, an icon, the name and a line of labels. A
 * workspace item or a saved one is a toggle button (`aria-pressed`); this
 * chat's item is always ticked and has no toggle. `actions` show on hover / focus at the
 * right edge; `actionsWidth` reserves their room.
 */
function SourceRow({
  item,
  icon,
  title,
  hint,
  meta,
  badges,
  extra,
  actions,
  actionsWidth,
  onToggle,
}: {
  item: SourceItem<unknown>
  icon: React.ReactNode
  title: string
  hint?: string
  meta?: React.ReactNode
  /** Status badges after `meta`, on the same line (e.g. extraction state). */
  badges?: React.ReactNode
  extra?: React.ReactNode
  actions?: React.ReactNode
  actionsWidth: "pr-8" | "pr-14" | "pr-20"
  onToggle: () => void
}) {
  const toggles = item.lane !== "chat"
  const ticked = item.ticked
  return (
    <li className="group/source-row relative" data-source-lane={item.lane}>
      {/* A div, not a button, so FileRowMeta's Re-extract button can nest. */}
      <div
        role={toggles ? "button" : undefined}
        tabIndex={toggles ? 0 : undefined}
        onClick={toggles ? onToggle : undefined}
        onKeyDown={
          toggles
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault()
                  onToggle()
                }
              }
            : undefined
        }
        aria-pressed={toggles ? ticked : undefined}
        title={hint ?? title}
        className={cn(
          "w-full flex items-start gap-2 px-2 py-1.5 rounded-md text-left transition-colors",
          "focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]",
          actionsWidth,
          ticked
            ? "bg-[var(--primary)]/10 ring-1 ring-[var(--primary)]/40"
            : "hover:bg-[var(--accent)]",
          toggles && "cursor-pointer"
        )}
      >
        <span
          aria-hidden
          className={cn(
            "mt-0.5 shrink-0 size-4 rounded-[4px] border inline-flex items-center justify-center transition-colors",
            ticked
              ? "bg-[var(--primary)] border-[var(--primary)] text-[var(--primary-foreground)]"
              : "border-[var(--border)] bg-transparent",
            !toggles && "opacity-70"
          )}
        >
          {ticked && <Check size={12} strokeWidth={3} />}
        </span>
        <span className="mt-0.5 shrink-0">{icon}</span>
        <div className="flex-1 min-w-0">
          <div
            className={cn(
              "text-xs font-medium truncate",
              ticked ? "text-[var(--primary)]" : "text-[var(--foreground)]"
            )}
          >
            {title}
          </div>
          <div className="mt-0.5 flex items-center gap-1 min-w-0 text-[10px] text-[var(--muted-foreground)]">
            <SourceLabels kind={item.kind} lane={item.lane} />
            {meta && <span className="truncate min-w-0">{meta}</span>}
            {badges}
          </div>
          {extra}
        </div>
      </div>
      {actions && (
        <div
          className="absolute top-1.5 right-1.5 flex items-center gap-0.5 opacity-0 group-hover/source-row:opacity-100 focus-within:opacity-100 transition-opacity"
          onClick={(e) => e.stopPropagation()}
        >
          {actions}
        </div>
      )}
    </li>
  )
}

function RowAction({
  label,
  title,
  onClick,
  destructive,
  spinning,
  disabled,
  children,
}: {
  label: string
  title: string
  onClick: () => void
  destructive?: boolean
  spinning?: boolean
  disabled?: boolean
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={title}
      className={cn(
        "p-1 rounded text-[var(--muted-foreground)] transition-colors",
        destructive
          ? "hover:bg-[var(--destructive)]/10 hover:text-[var(--destructive)]"
          : "hover:bg-[var(--accent)] hover:text-[var(--foreground)]",
        spinning && "animate-spin"
      )}
    >
      {children}
    </button>
  )
}

type FilePreview = "pdf" | "image" | "docx" | "csv" | "text"

function filePreview(file: UploadedFile): FilePreview | null {
  const lower = file.name.toLowerCase()
  if (file.type === "application/pdf" || lower.endsWith(".pdf")) return "pdf"
  // The data URL lives in IndexedDB (store v32); resolved on click.
  if (file.extractedKind === "image") return "image"
  if (
    file.type ===
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document" ||
    lower.endsWith(".docx")
  )
    return "docx"
  if (file.type === "text/csv" || lower.endsWith(".csv")) return "csv"
  if (
    lower.endsWith(".txt") ||
    lower.endsWith(".json") ||
    file.type === "text/plain" ||
    file.type === "application/json"
  )
    return "text"
  return null
}

/** Open an image file in the shared right-side viewer (its data URL is in IndexedDB). */
export function openImageFile(file: UploadedFile) {
  void getFileImageDataUrl(file).then((url) => {
    if (!url) {
      toast.error("Image preview not available on this device")
      return
    }
    openImageViewer({
      images: [
        {
          id: file.id,
          url,
          alt: file.name,
          filename: file.name,
          sizeBytes: file.size,
          format: (file.type.split("/")[1] ?? "png").toLowerCase(),
        },
      ],
    })
  })
}

function openFilePreview(file: UploadedFile, kind: FilePreview) {
  if (kind === "pdf") openPdf({ fileId: file.id })
  else if (kind === "image") openImageFile(file)
  else if (kind === "docx") openDocxViewer({ fileId: file.id })
  else if (kind === "csv") openCsvViewer({ fileId: file.id })
  else openTextViewer({ fileId: file.id })
}

function FileSourceRow({
  item,
  mounted,
  onToggle,
  onRemove,
}: {
  item: SourceItem<UploadedFile>
  mounted: boolean
  onToggle: () => void
  onRemove: () => void
}) {
  const file = item.row
  const preview = filePreview(file)
  const removable = item.lane === "chat"
  const count = (preview ? 1 : 0) + (removable ? 1 : 0)
  return (
    <SourceRow
      item={item}
      icon={getFileIcon(file.type)}
      title={file.name}
      meta={
        <>
          {formatFileSize(file.size)}
          {mounted && item.lane === "workspace" && (
            <> · {format(new Date(file.uploadedAt), "MMM d, yyyy")}</>
          )}
        </>
      }
      badges={<FileRowMeta file={file} className="shrink-0" />}
      extra={
        <>
          {file.keyTopics && file.keyTopics.length > 0 && (
            <div
              className="mt-1 text-[10px] text-[var(--muted-foreground)] truncate"
              title={file.summary}
            >
              {file.keyTopics.slice(0, 4).join(" · ")}
            </div>
          )}
        </>
      }
      actionsWidth={count === 2 ? "pr-14" : "pr-8"}
      onToggle={onToggle}
      actions={
        count === 0 ? undefined : (
          <>
            {preview && (
              <RowAction
                label={`Preview "${file.name}"`}
                title="Preview"
                onClick={() => openFilePreview(file, preview)}
              >
                <Eye size={12} />
              </RowAction>
            )}
            {removable && (
              <RowAction
                label={`Remove ${file.name} from this chat`}
                title="Remove from this chat"
                destructive
                onClick={onRemove}
              >
                <X size={12} />
              </RowAction>
            )}
          </>
        )
      }
    />
  )
}

function WebPageSourceRow({
  item,
  refreshing,
  onToggle,
  onRefresh,
  onRemove,
}: {
  item: SourceItem<UrlBookmark>
  refreshing: boolean
  onToggle: () => void
  onRefresh: () => void
  onRemove: () => void
}) {
  const page = item.row
  return (
    <SourceRow
      item={item}
      icon={
        page.faviconUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={page.faviconUrl}
            alt=""
            className="shrink-0 size-3.5 rounded-sm"
            onError={(e) => {
              ;(e.currentTarget as HTMLImageElement).style.display = "none"
            }}
          />
        ) : (
          <Globe size={12} className="text-[var(--muted-foreground)]" />
        )
      }
      title={page.title || page.url}
      hint={page.url}
      meta={
        <span className="inline-flex items-center gap-1 min-w-0">
          <ExternalLink size={9} className="shrink-0" />
          <span className="truncate">{stripUrlScheme(page.url)}</span>
        </span>
      }
      extra={
        <div
          className="text-[10px] text-[var(--muted-foreground)] mt-0.5"
          title={format(new Date(page.fetchedAt), "MMM d, yyyy · h:mm a")}
        >
          Fetched {formatDistanceToNow(new Date(page.fetchedAt), { addSuffix: true })}
          {page.contentTruncated && " · truncated"}
        </div>
      }
      actionsWidth="pr-20"
      onToggle={onToggle}
      actions={
        <>
          <RowAction
            label={`Preview ${page.title}`}
            title="Preview"
            onClick={() => openUrlPreview({ bookmarkId: page.id })}
          >
            <Eye size={12} />
          </RowAction>
          <RowAction
            label={`Refresh ${page.title}`}
            title="Re-fetch this page"
            spinning={refreshing}
            disabled={refreshing}
            onClick={onRefresh}
          >
            <RefreshCw size={12} />
          </RowAction>
          <RowAction
            label={`Remove ${page.title}`}
            title={item.lane === "chat" ? "Remove from this chat" : "Remove from workspace"}
            destructive
            onClick={onRemove}
          >
            <X size={12} />
          </RowAction>
        </>
      }
    />
  )
}

function McpSourceRow({
  item,
  serverName,
  onToggle,
  onRemove,
}: {
  item: SourceItem<McpResource>
  serverName: string | undefined
  onToggle: () => void
  onRemove: () => void
}) {
  const resource = item.row
  return (
    <SourceRow
      item={item}
      icon={<FileText size={12} className="text-[var(--muted-foreground)]" />}
      title={resource.name}
      hint={`${serverName ?? "Unknown server"} · ${resource.uri}`}
      meta={`${serverName ?? "Unknown server"} · ${resource.uri}`}
      actionsWidth="pr-8"
      onToggle={onToggle}
      actions={
        <RowAction
          label={`Remove ${resource.name}`}
          title={item.lane === "chat" ? "Remove from this chat" : "Remove from workspace"}
          destructive
          onClick={onRemove}
        >
          <X size={12} />
        </RowAction>
      }
    />
  )
}

function SavedSourceRow({
  item,
  onToggle,
  onRemove,
}: {
  item: SourceItem<SavedItem>
  onToggle: () => void
  onRemove: () => void
}) {
  const saved = item.row
  const title = savedItemTitle(saved)
  return (
    <SourceRow
      item={item}
      icon={
        saved.type === "artifact" ? (
          <span className="text-[var(--muted-foreground)]">{artifactKindIcon(saved.row)}</span>
        ) : (
          <FileText size={12} className="text-[var(--muted-foreground)]" />
        )
      }
      title={title}
      hint={`${title} (from Saved). Each message sends its latest version.`}
      meta={
        saved.type === "artifact"
          ? saved.row.kind === "code" && saved.row.language
            ? saved.row.language
            : saved.row.kind
          : saved.row.kind === "explained"
            ? "explained"
            : "note"
      }
      actionsWidth="pr-14"
      onToggle={onToggle}
      actions={
        <>
          <RowAction
            label={`Show ${title} in Saved`}
            title="Show in Saved"
            onClick={() => openSavedTab({ focusId: saved.id })}
          >
            <Eye size={12} />
          </RowAction>
          <RowAction
            label={`Remove ${title} from this chat`}
            title="Remove from this chat (the saved item stays)"
            destructive
            onClick={onRemove}
          >
            <X size={12} />
          </RowAction>
        </>
      }
    />
  )
}

/** This chat's Use in chat links, resolved against the saved items. */
function useConversationSavedLinks(): LinkedSavedItem[] {
  const conversation = useActiveConversation()
  const artifacts = useStore((s) => s.artifacts)
  const notes = useStore((s) => s.notes)
  return useMemo(
    () => linkedSavedItems(conversation, { artifacts, notes }),
    [conversation, artifacts, notes]
  )
}

/** The rail's Sources badge: how many items the tab lists. */
export function useSourcesCount(): number {
  const files = { workspace: useWorkspaceResources(), chat: useConversationPrivateFiles(), ticked: [] }
  const webPages = {
    workspace: useWorkspaceUrlBookmarks(),
    chat: useConversationPrivateUrlBookmarks(),
    ticked: [],
  }
  const mcpResources = {
    workspace: useWorkspaceMcpResources(),
    chat: useConversationPrivateMcpResources(),
    ticked: [],
  }
  const saved = useConversationSavedLinks()
  return sourceItemCount(sourceItems({ files, webPages, mcpResources, saved }))
}
