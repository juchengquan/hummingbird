"use client"

import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/**
 * The Sources tab's **Add web page** dialog: paste a URL, the server
 * fetches and extracts it, the caller saves it as a workspace web page
 * (`UrlBookmark`). Stays open while the fetch runs; the caller's `onAdd`
 * closes it on success.
 */
export function AddWebPageDialog({
  open,
  onOpenChange,
  onAdd,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onAdd: (url: string) => Promise<void>
}) {
  const [url, setUrl] = useState("")
  const [submitting, setSubmitting] = useState(false)

  const close = () => {
    if (submitting) return
    setUrl("")
    onOpenChange(false)
  }

  const submit = async () => {
    const trimmed = url.trim()
    if (!trimmed) return
    setSubmitting(true)
    try {
      await onAdd(trimmed)
      setUrl("")
    } finally {
      setSubmitting(false)
    }
  }

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 backdrop-blur-sm pt-32"
      onClick={(e) => e.target === e.currentTarget && close()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Add a web page"
        className="w-full max-w-md mx-4 rounded-lg bg-[var(--background)] border border-[var(--border)] shadow-lg"
      >
        <div className="px-4 py-3 border-b border-[var(--border)]">
          <h2 className="text-sm font-medium text-[var(--foreground)]">
            Add a web page
          </h2>
          <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
            The server fetches the page, extracts its text (up to 200 KB) and
            keeps a copy in the workspace, ticked for this chat. Private URLs
            and IP addresses are rejected.
          </p>
        </div>
        <div className="px-4 py-3 space-y-2">
          <Input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !submitting) {
                e.preventDefault()
                void submit()
              }
              if (e.key === "Escape") close()
            }}
            placeholder="https://example.com/article"
            className="text-sm font-mono"
            autoFocus
            type="url"
          />
        </div>
        <div className="px-4 py-3 border-t border-[var(--border)] flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={close} disabled={submitting}>
            Cancel
          </Button>
          <Button type="button" onClick={() => void submit()} disabled={submitting || !url.trim()}>
            {submitting ? "Fetching…" : "Add web page"}
          </Button>
        </div>
      </div>
    </div>
  )
}
