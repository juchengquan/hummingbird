"use client"

import { useMemo, useRef, useState } from "react"
import { DeleteConfirmDialog } from "@/components/delete-confirm-dialog"
import {
  openCsvViewer,
  openDocxViewer,
  openPdf,
  openTextViewer,
} from "@/components/right-panel-slot"
import {
  useStore,
  useWorkspaceResources,
  useConversationSelectedFileIds,
} from "@/client/hooks/use-store"
import { useWorkspaceFileUpload } from "@/client/hooks/use-workspace-file-upload"
import { useMounted } from "@/client/hooks/use-mounted"
import { NotesTab } from "@/components/panels/notes-tab"
import { ArtifactsTab } from "@/components/panels/artifacts-tab"
import { PinsTab } from "@/components/panels/pins-tab"
import { ToolsTab } from "@/components/panels/tools-tab"
import { SkillsTab } from "@/components/panels/skills-tab"
import { ProjectTasksPanel } from "@/components/panels/project-tasks-panel"
import { FilesTabBody } from "@/components/panels/files-tab-body"
import { SourcesTab, openImageFile } from "@/components/panels/sources-tab"

interface ChatResourcesPanelProps {
  /**
   * `chat` (default): the body of the active rail tab
   * (`resourcesSidebarTab`); Sources lets the user tick what the AI reads
   * in the active conversation.
   *
   * `manage`: Sources becomes the workspace's file library, with no
   * conversation context (the workspaces screen's rail, PLAN-right-rail
   * D3): no ticks, per-row delete.
   */
  mode?: "chat" | "manage"
}

export function ChatResourcesPanel({ mode = "chat" }: ChatResourcesPanelProps = {}) {
  // `mode` only changes how Sources renders. The active tab always follows
  // the persisted `resourcesSidebarTab`, in a chat or on the workspaces
  // screen. An id no tab has (an older build's, in another tab) shows
  // Sources.
  const tab = useStore((s) => s.resourcesSidebarTab)

  return (
    <div className="flex flex-col w-full h-full min-h-0">
      {/* The icon column in <ResourcesSidebar/> (or the drawer's strip) is
          the tab switcher; this renders the active tab's body. */}
      {tab === "project" ? (
        <ProjectTasksPanel />
      ) : tab === "notes" ? (
        <NotesTab />
      ) : tab === "artifacts" ? (
        <ArtifactsTab />
      ) : tab === "pins" ? (
        <PinsTab />
      ) : tab === "tools" ? (
        <ToolsTab />
      ) : tab === "skills" ? (
        <SkillsTab />
      ) : mode === "manage" ? (
        <WorkspaceFilesManager />
      ) : (
        <SourcesTab />
      )}
    </div>
  )
}

/** The workspaces screen's Sources: the workspace file library, managed. */
function WorkspaceFilesManager() {
  const removeFile = useStore((s) => s.removeFile)
  const setActiveView = useStore((s) => s.setActiveView)
  const toggleFileSelection = useStore((s) => s.toggleConversationFileSelection)
  const selectedFileIds = useConversationSelectedFileIds()
  const resources = useWorkspaceResources()
  const { upload, error } = useWorkspaceFileUpload()
  const mounted = useMounted()

  const fileInputRef = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState("")
  // The trash button stages a confirmation rather than deleting
  // immediately. Holds the file id pending confirmation.
  const [confirmDeleteFileId, setConfirmDeleteFileId] = useState<string | null>(
    null
  )

  const filtered = useMemo(() => {
    if (!query.trim()) return resources
    const q = query.toLowerCase()
    return resources.filter((f) => f.name.toLowerCase().includes(q))
  }, [resources, query])

  const attachedCount = useMemo(
    () => resources.filter((f) => selectedFileIds.includes(f.id)).length,
    [resources, selectedFileIds]
  )

  return (
    <div className="flex flex-col h-full min-h-0">
      <FilesTabBody
        mode="manage"
        resources={resources}
        attachedCount={attachedCount}
        query={query}
        setQuery={setQuery}
        filtered={filtered}
        selectedFileIds={selectedFileIds}
        toggleFileSelection={toggleFileSelection}
        onRequestDelete={setConfirmDeleteFileId}
        onOpenPdf={(fileId) => openPdf({ fileId })}
        onOpenImage={(fileId) => {
          const file = resources.find((f) => f.id === fileId)
          if (file) openImageFile(file)
        }}
        onOpenDocx={(fileId) => openDocxViewer({ fileId })}
        onOpenText={(fileId) => openTextViewer({ fileId })}
        onOpenCsv={(fileId) => openCsvViewer({ fileId })}
        mounted={mounted}
        error={error}
        fileInputRef={fileInputRef}
        handleUpload={upload}
        setActiveView={setActiveView}
      />
      <DeleteConfirmDialog
        open={confirmDeleteFileId !== null}
        onOpenChange={(open) => !open && setConfirmDeleteFileId(null)}
        title={
          <>
            Delete &ldquo;
            {confirmDeleteFileId
              ? resources.find((r) => r.id === confirmDeleteFileId)?.name ?? "file"
              : "file"}
            &rdquo;?
          </>
        }
        description={
          <>
            This removes the file from the workspace and deletes its local
            blob.{" "}
            <span className="font-medium text-[var(--foreground)]">
              This action cannot be undone.
            </span>
          </>
        }
        onConfirm={() => {
          if (confirmDeleteFileId) removeFile(confirmDeleteFileId)
        }}
      />
    </div>
  )
}
