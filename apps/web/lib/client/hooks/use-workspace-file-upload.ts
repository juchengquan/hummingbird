"use client"
import "client-only"

/**
 * Upload picked files into the active workspace's library — the Sources
 * tab's **Upload file** and the workspaces screen's manage view. Each file
 * gets a `resources` row, is ticked on the active conversation (the Files
 * tab's behaviour since it shipped), has its text extracted and its bytes
 * persisted. A validation failure is returned as `error` for the caller to
 * show.
 */
import { useCallback, useState } from "react"

import { useStore } from "@/client/hooks/use-store"
import { processSelectedFiles } from "@/client/file-utils"
import { runExtraction } from "@/client/extract"
import { persistFile } from "@/client/files/persist"
import { FILE_SIZE_LIMIT, IMAGE_SIZE_LIMIT } from "@/shared/upload-config"

export function useWorkspaceFileUpload(): {
  upload: (list: FileList | null) => void
  error: string | null
} {
  const activeWorkspaceId = useStore((s) => s.activeWorkspaceId)
  const addFile = useStore((s) => s.addFile)
  const addResource = useStore((s) => s.addResource)
  const toggleFileSelection = useStore((s) => s.toggleConversationFileSelection)
  const setFileExtraction = useStore((s) => s.setFileExtraction)
  const setFileStorage = useStore((s) => s.setFileStorage)
  const [error, setError] = useState<string | null>(null)

  const upload = useCallback(
    (list: FileList | null) => {
      setError(null)
      const processed = processSelectedFiles(list, {
        maxSize: FILE_SIZE_LIMIT,
        maxImageSize: IMAGE_SIZE_LIMIT,
        onValidationError: setError,
      })
      processed.forEach(({ meta, source }) => {
        addFile(meta)
        addResource(activeWorkspaceId, meta.id)
        toggleFileSelection(meta.id)
        void runExtraction(meta.id, source, setFileExtraction)
        void persistFile(source, meta.id, meta.name).then((result) => {
          if (result.storagePath) {
            setFileStorage(meta.id, { storagePath: result.storagePath })
          }
        })
      })
    },
    [addFile, addResource, activeWorkspaceId, toggleFileSelection, setFileExtraction, setFileStorage],
  )

  return { upload, error }
}
