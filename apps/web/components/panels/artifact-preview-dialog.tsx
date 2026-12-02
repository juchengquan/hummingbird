"use client"

import { useState, useRef } from "react"
import {
  Code2,
  Download,
  Eye,
  FileText,
  Braces,
  History,
  Pin,
  PinOff,
  Trash2,
  Copy,
  Send,
  Pencil,
  Check,
  X,
  Image as ImageIcon,
  Table,
  MessageSquarePlus,
} from "lucide-react"
import { cn } from "@/shared/utils"
import { apiClient } from "@/client/api-client"
import { triggerDownload } from "@/client/download"
import { parseStorageObjectPath } from "@/shared/storage-url"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useStore } from "@/client/hooks/use-store"
import { CodeHighlight, JsonHighlight } from "@/components/code-highlight"
import { MarkdownPreview } from "@/components/markdown-preview"
import { detectArtifactShell } from "@/client/live-artifact/detect"
import { openLiveArtifact } from "@/components/right-panel-slot"
import type { Artifact } from "@/shared/types"
import { CitationTableView } from "@/components/panels/citation-table"
import { parseCitationTable } from "@/shared/artifacts/citation-table"
import { useArtifactAssetUrl } from "@/client/artifacts/artifact-asset"
import { ArtifactHistoryPanel } from "@/components/panels/artifact-history-panel"

/**
 * An artifact opened from the Saved tab (docs/PLAN-right-rail.md, wave 2;
 * once the Artifacts tab's own dialog): its content by kind, rename,
 * version history, and the actions — preview a live artifact, send to the
 * editor, copy, pin, delete, and Use in chat for a text artifact.
 */

export function artifactKindIcon(artifact: Artifact) {
  if (artifact.kind === "code") return <Code2 size={12} />
  if (artifact.kind === "json") return <Braces size={12} />
  if (artifact.kind === "image") return <ImageIcon size={12} />
  if (artifact.kind === "table") return <Table size={12} />
  return <FileText size={12} />
}

function ArtifactFileDownload({ artifact }: { artifact: Artifact }) {
  const updateStoragePath = useStore((s) => s.updateArtifactStoragePath)
  // Guard a concurrent in-flight click; resets after each attempt.
  const inFlight = useRef(false)
  // Store v34: `storagePath` may be an `hb-blob:` reference into
  // IndexedDB — resolve it; until then the link is inert.
  const resolved = useArtifactAssetUrl(artifact)

  if (resolved.status !== "ready") {
    const missing = resolved.status === "missing"
    return (
      <span
        aria-busy={!missing}
        title={missing ? "File unavailable on this device" : "Loading…"}
        className={cn(
          "flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--muted)] px-3 py-2 text-sm text-[var(--muted-foreground)]",
          !missing && "animate-pulse"
        )}
      >
        <Download className="size-4" />
        <span className="font-medium">{artifact.title}</span>
        {missing && <span className="text-xs">unavailable</span>}
      </span>
    )
  }
  const href = resolved.url

  const onClick = async (e: React.MouseEvent<HTMLAnchorElement>) => {
    const path = parseStorageObjectPath(href)
    if (!path) return // data: / unrecognized → native <a download>
    e.preventDefault()
    if (inFlight.current) return
    inFlight.current = true
    try {
      const fresh = await apiClient.files.refreshUrl(path)
      if (fresh) updateStoragePath(artifact.id, fresh)
      triggerDownload(fresh ?? href, artifact.title)
    } finally {
      inFlight.current = false
    }
  }

  return (
    <a
      href={href}
      download={artifact.title}
      onClick={onClick}
      className="flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--muted)] px-3 py-2 text-sm hover:bg-[var(--accent)]"
    >
      <Download className="size-4" />
      <span className="font-medium">{artifact.title}</span>
    </a>
  )
}

function ArtifactImage({ artifact }: { artifact: Artifact }) {
  const updateStoragePath = useStore((s) => s.updateArtifactStoragePath)
  // One attempt per mount — a path that refuses to re-sign must not loop.
  const refreshed = useRef(false)
  // Store v34: resolve an `hb-blob:` reference before it can reach `src`.
  const resolved = useArtifactAssetUrl(artifact)

  if (resolved.status !== "ready") {
    const missing = resolved.status === "missing"
    return (
      <div
        aria-busy={!missing}
        className={cn(
          "flex h-48 w-72 max-w-full flex-col items-center justify-center gap-2 rounded-md bg-[var(--muted)] text-xs text-[var(--muted-foreground)]",
          !missing && "animate-pulse"
        )}
      >
        <ImageIcon className="size-5" />
        {missing ? "Image unavailable on this device" : null}
      </div>
    )
  }
  const src = resolved.url

  const onError = async () => {
    if (refreshed.current) return
    refreshed.current = true
    const path = parseStorageObjectPath(src)
    if (!path) return
    const fresh = await apiClient.images.refreshUrl(path)
    if (fresh) updateStoragePath(artifact.id, fresh)
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element -- data: URLs + signed Supabase URLs with unknown dimensions; next/image doesn't fit.
    <img
      src={src}
      alt={artifact.title}
      onError={onError}
      className="max-w-full max-h-[50vh] rounded-md object-contain"
    />
  )
}

interface ArtifactPreviewDialogProps {
  artifact: Artifact | null
  onClose: () => void
  /** Use in chat (text artifacts, a chat open): present → the button
   *  shows; `inChat` says whether this chat already uses it. */
  useInChat?: { inChat: boolean; onToggle: () => void }
  onCopy: (a: Artifact) => void
  onSendToEditor: (a: Artifact) => void
  onTogglePin: (a: Artifact) => void
  onRename: (a: Artifact, title: string) => void
  onDelete: (a: Artifact) => void
  onChangeContent: (a: Artifact, content: string) => void
}

export function ArtifactPreviewDialog({
  artifact,
  onClose,
  useInChat,
  onCopy,
  onSendToEditor,
  onTogglePin,
  onRename,
  onDelete,
  onChangeContent,
}: ArtifactPreviewDialogProps) {
  const [editingTitle, setEditingTitle] = useState(false)
  const [titleDraft, setTitleDraft] = useState("")
  const [historyOpen, setHistoryOpen] = useState(false)

  const canShowHistory =
    !!artifact &&
    (artifact.versions?.length ?? 0) > 0 &&
    artifact.kind !== "image" &&
    artifact.kind !== "file"

  const startEditTitle = () => {
    if (!artifact) return
    setTitleDraft(artifact.title)
    setEditingTitle(true)
  }
  const saveTitle = () => {
    if (!artifact) return
    const t = titleDraft.trim()
    if (t && t !== artifact.title) onRename(artifact, t)
    setEditingTitle(false)
  }

  return (
    <Dialog
      open={artifact !== null}
      onOpenChange={(v) => {
        if (!v) {
          setEditingTitle(false)
          onClose()
        }
      }}
    >
      <DialogContent className="sm:max-w-2xl max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 min-w-0">
            {artifact &&
              (artifact.kind === "code" ? (
                <Code2 size={14} />
              ) : artifact.kind === "json" ? (
                <Braces size={14} />
              ) : artifact.kind === "image" ? (
                <ImageIcon size={14} />
              ) : (
                <FileText size={14} />
              ))}
            {editingTitle ? (
              <div className="flex-1 flex items-center gap-1">
                <Input
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") saveTitle()
                    if (e.key === "Escape") setEditingTitle(false)
                  }}
                  autoFocus
                  className="h-7 text-sm"
                />
                <Button size="icon" variant="ghost" onClick={saveTitle} className="h-7 w-7">
                  <Check size={14} />
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  onClick={() => setEditingTitle(false)}
                  className="h-7 w-7"
                >
                  <X size={14} />
                </Button>
              </div>
            ) : (
              <>
                <span className="truncate">{artifact?.title}</span>
                <Button
                  size="icon"
                  variant="ghost"
                  onClick={startEditTitle}
                  className="h-6 w-6 text-[var(--muted-foreground)]"
                  aria-label="Rename"
                >
                  <Pencil size={12} />
                </Button>
                {canShowHistory && (
                  <Button
                    size="icon"
                    variant="ghost"
                    className="h-6 w-6 text-[var(--muted-foreground)]"
                    onClick={() => setHistoryOpen((v) => !v)}
                    aria-label="Version history"
                    title="Version history"
                  >
                    <History size={12} />
                  </Button>
                )}
              </>
            )}
            {artifact?.kind === "code" && artifact.language && (
              <span className="ml-auto text-[10px] px-1.5 py-0.5 rounded bg-[var(--secondary)] font-mono text-[var(--muted-foreground)]">
                {artifact.language}
              </span>
            )}
          </DialogTitle>
        </DialogHeader>

        <div className="flex-1 min-h-0 overflow-auto rounded-md border border-[var(--border)] bg-[var(--background)]">
          {historyOpen && canShowHistory ? (
            <ArtifactHistoryPanel artifact={artifact} onClose={() => setHistoryOpen(false)} />
          ) : (
            artifact?.kind === "code" ? (
            <CodeHighlight code={artifact.content} language={artifact.language} />
          ) : artifact?.kind === "json" ? (
            <JsonHighlight content={artifact.content} />
          ) : artifact?.kind === "markdown" ? (
            <MarkdownPreview content={artifact.content} />
          ) : artifact?.kind === "image" ? (
            <div className="flex flex-col items-center p-4">
              <ArtifactImage artifact={artifact} />
              {artifact.content && (
                <p className="mt-3 text-xs text-[var(--muted-foreground)] text-center max-w-md">
                  {artifact.content}
                </p>
              )}
            </div>
          ) : artifact?.kind === "file" ? (
            <div className="flex flex-col items-center gap-3 p-6">
              <ArtifactFileDownload artifact={artifact} />
              <p className="text-xs text-[var(--muted-foreground)]">
                Generated by the code interpreter
              </p>
            </div>
          ) : artifact?.kind === "table" ? (
            (() => {
              const table = parseCitationTable(artifact.content)
              return table ? (
                <CitationTableView
                  data={table}
                  onChange={(next) =>
                    onChangeContent(artifact, JSON.stringify(next))
                  }
                />
              ) : (
                <pre className="text-xs p-3 whitespace-pre-wrap break-words font-mono">
                  {artifact.content}
                </pre>
              )
            })()
          ) : (
            <pre className="text-xs p-3 whitespace-pre-wrap break-words font-mono">
              {artifact?.content}
            </pre>
          )
          )}
        </div>

        {artifact && (
          <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[var(--border)]">
            {artifact.kind === "code" &&
              detectArtifactShell({
                language: artifact.language,
                content: artifact.content,
              }).renderable && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => openLiveArtifact({ artifactId: artifact.id })}
                  className="gap-1.5"
                >
                  <Eye size={12} />
                  Preview
                </Button>
              )}
            {useInChat && (
              <Button
                size="sm"
                variant={useInChat.inChat ? "secondary" : "default"}
                onClick={useInChat.onToggle}
                aria-pressed={useInChat.inChat}
                className="gap-1.5"
                title={
                  useInChat.inChat
                    ? "In this chat's Sources. Click to stop using it here."
                    : "Add to this chat's Sources: each turn sends its latest version."
                }
              >
                {useInChat.inChat ? <Check size={12} /> : <MessageSquarePlus size={12} />}
                {useInChat.inChat ? "In this chat" : "Use in chat"}
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => onSendToEditor(artifact)} className="gap-1.5">
              <Send size={12} />
              Send to editor
            </Button>
            <Button size="sm" variant="ghost" onClick={() => onCopy(artifact)} className="gap-1.5">
              <Copy size={12} />
              Copy
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onTogglePin(artifact)}
              className={cn("gap-1.5", artifact.pinned && "text-amber-500")}
            >
              {artifact.pinned ? <PinOff size={12} /> : <Pin size={12} />}
              {artifact.pinned ? "Unpin" : "Pin"}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onDelete(artifact)}
              className="ml-auto gap-1.5 text-[var(--destructive)] hover:text-[var(--destructive)] hover:bg-[var(--destructive)]/10"
            >
              <Trash2 size={12} />
              Delete
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
