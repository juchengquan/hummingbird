"use client"

import { useMemo, useState } from "react"
import { FileText } from "lucide-react"

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import type { McpServer } from "@/shared/types"

/**
 * The Sources tab's **Add from MCP…** picker: every resource discovered
 * on the workspace's MCP servers (each server's cached
 * `capabilities.resources`), searchable by name, URI or server.
 */
export function McpResourcePickerDialog({
  open,
  onOpenChange,
  servers,
  onPick,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  servers: McpServer[]
  onPick: (
    pick: { server: McpServer; uri: string; name: string; description?: string; mimeType?: string }
  ) => void
}) {
  const [query, setQuery] = useState("")
  // Flatten resources across all servers, filter live ones.
  const flattened = useMemo(() => {
    const out: {
      server: McpServer
      uri: string
      name: string
      description?: string
      mimeType?: string
    }[] = []
    for (const server of servers) {
      for (const r of server.capabilities?.resources ?? []) {
        out.push({
          server,
          uri: r.uri,
          name: r.name ?? r.uri,
          description: r.description,
          mimeType: r.mimeType,
        })
      }
    }
    return out
  }, [servers])

  const filtered = useMemo(() => {
    if (!query.trim()) return flattened
    const q = query.toLowerCase()
    return flattened.filter(
      (r) =>
        r.name.toLowerCase().includes(q) ||
        r.uri.toLowerCase().includes(q) ||
        r.server.name.toLowerCase().includes(q)
    )
  }, [flattened, query])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add a resource to the workspace</DialogTitle>
          <DialogDescription>
            Pick from resources discovered on your configured MCP servers.
            Need more? Hit the refresh button on a server row in workspace
            settings.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 py-2">
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search resources"
            className="text-sm"
            autoFocus
          />
          <div className="max-h-[280px] overflow-y-auto rounded-md border border-[var(--border)] divide-y divide-[var(--border)]">
            {filtered.length === 0 ? (
              <p className="px-3 py-6 text-center text-[11px] text-[var(--muted-foreground)]">
                {flattened.length === 0
                  ? "No discovered resources yet — try refreshing a server in workspace settings."
                  : `No resources match "${query}".`}
              </p>
            ) : (
              filtered.map((r, i) => (
                <button
                  key={`${r.server.id}::${r.uri}::${i}`}
                  type="button"
                  onClick={() => onPick(r)}
                  className="w-full px-3 py-2 text-left flex items-start gap-2 hover:bg-[var(--accent)] transition-colors"
                >
                  <FileText size={12} className="mt-0.5 shrink-0 text-[var(--muted-foreground)]" />
                  <div className="flex-1 min-w-0">
                    <div className="text-xs font-medium truncate text-[var(--foreground)]">
                      {r.name}
                    </div>
                    <div className="text-[10px] text-[var(--muted-foreground)] truncate">
                      {r.server.name} · {r.uri}
                    </div>
                    {r.description && (
                      <div className="text-[10px] text-[var(--muted-foreground)] truncate mt-0.5">
                        {r.description}
                      </div>
                    )}
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
