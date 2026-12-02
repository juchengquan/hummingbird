"use client"

import { useEffect, useRef, useState } from "react"
import { format } from "date-fns"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { Switch } from "@/components/ui/switch"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useStore } from "@/client/hooks/use-store"
import { CHAT_MODELS } from "@/shared/models"
import { WorkspaceMcpSection } from "@/components/panels/workspace-mcp-section"
import { ScheduleSection } from "@/components/panels/schedule-section"
import {
  useWorkspaceSettings,
  type WorkspaceSettingsSection,
} from "@/components/panels/workspace-settings-store"
import type { Workspace } from "@/shared/types"

/** The app's one workspace settings sheet, opened through
 *  `openWorkspaceSettings` (`workspace-settings-store.ts`). */
export function WorkspaceSettingsHost() {
  const target = useWorkspaceSettings((s) => s.target)
  const close = useWorkspaceSettings((s) => s.close)
  return (
    <WorkspaceDetailSheet
      // A new target remounts the sheet so its section scroll runs again.
      key={target ? `${target.workspaceId}:${target.section ?? ""}` : "closed"}
      workspaceId={target?.workspaceId ?? null}
      section={target?.section}
      onClose={close}
    />
  )
}

interface WorkspaceDetailSheetProps {
  workspaceId: string | null
  /** Scroll this section into view when the sheet opens. */
  section?: WorkspaceSettingsSection
  onClose: () => void
}

export function WorkspaceDetailSheet({ workspaceId, section, onClose }: WorkspaceDetailSheetProps) {
  const workspace = useStore((s) =>
    workspaceId ? s.workspaces.find((w) => w.id === workspaceId) ?? null : null
  )
  if (!workspace) return null
  return (
    <Sheet open={true} onOpenChange={(o) => { if (!o) onClose() }}>
      <SheetContent
        side="right"
        className="w-[480px] max-w-full sm:max-w-[90vw] p-0 gap-0 flex flex-col"
      >
        <WorkspaceDetailBody workspace={workspace} section={section} />
      </SheetContent>
    </Sheet>
  )
}

function WorkspaceDetailBody({
  workspace,
  section,
}: {
  workspace: Workspace
  section?: WorkspaceSettingsSection
}) {
  const renameWorkspace = useStore((s) => s.renameWorkspace)
  const setWorkspaceSystemPrompt = useStore((s) => s.setWorkspaceSystemPrompt)
  const setWorkspaceDefaultModel = useStore((s) => s.setWorkspaceDefaultModel)
  const setWorkspaceProjectConfig = useStore((s) => s.setWorkspaceProjectConfig)

  // Local editable name with auto-save on blur (or Enter). Reset when the
  // viewed workspace changes.
  const [name, setName] = useState(workspace.name)
  useEffect(() => {
    setName(workspace.name)
  }, [workspace.id, workspace.name])

  // Opened at a section (the Tools tab's "Manage connections…"): bring it
  // into view once the sheet has laid out.
  const mcpRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (section !== "mcp") return
    const id = requestAnimationFrame(() =>
      mcpRef.current?.scrollIntoView({ block: "start" })
    )
    return () => cancelAnimationFrame(id)
  }, [section])

  const commitName = () => {
    const trimmed = name.trim()
    if (trimmed && trimmed !== workspace.name) renameWorkspace(workspace.id, trimmed)
    else setName(workspace.name)
  }

  return (
    <>
      <SheetHeader className="shrink-0 pl-4 pr-12 py-2.5 border-b border-[var(--border)] flex-row items-center gap-2 space-y-0">
        <SheetTitle className="text-sm font-medium truncate flex-1 min-w-0">
          Workspace settings
        </SheetTitle>
      </SheetHeader>

      <div className="flex-1 min-h-0 overflow-y-auto p-5 space-y-5">
        <div>
          <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
            Name
          </label>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            onBlur={commitName}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault()
                ;(e.target as HTMLInputElement).blur()
              }
              if (e.key === "Escape") setName(workspace.name)
            }}
            placeholder="Workspace name"
            className="mt-1 text-sm"
          />
        </div>

        <div>
          <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
            System prompt
          </label>
          <Textarea
            value={workspace.systemPrompt ?? ""}
            onChange={(e) => setWorkspaceSystemPrompt(workspace.id, e.target.value)}
            placeholder="Optional. Prepended to every chat in this workspace."
            className="mt-1 text-xs resize-y min-h-[160px]"
            rows={8}
          />
          <p className="mt-1 text-[10px] text-[var(--muted-foreground)]">
            Give the workspace a persona, role, or style. Each chat in this workspace
            inherits this prompt automatically.
          </p>
        </div>

        <div>
          <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
            Default model
          </label>
          <Select
            value={workspace.defaultModel ?? "__none__"}
            onValueChange={(v) =>
              setWorkspaceDefaultModel(workspace.id, v === "__none__" ? "" : v)
            }
          >
            <SelectTrigger
              className="mt-1 text-xs h-8"
              aria-label="Default model for this workspace"
            >
              <SelectValue placeholder="No preference" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__" className="text-xs">
                No preference
              </SelectItem>
              {Object.entries(
                CHAT_MODELS.reduce<Record<string, typeof CHAT_MODELS>>((acc, m) => {
                  if (!acc[m.provider]) acc[m.provider] = []
                  acc[m.provider].push(m)
                  return acc
                }, {})
              ).map(([provider, models]) => (
                <SelectGroup key={provider}>
                  <SelectLabel>{provider}</SelectLabel>
                  {models.map((m) => (
                    <SelectItem key={m.id} value={m.id} className="text-xs">
                      {m.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              ))}
            </SelectContent>
          </Select>
          <p className="mt-1 text-[10px] text-[var(--muted-foreground)]">
            Auto-applied when you open this workspace. The chat-input model picker
            still overrides per session.
          </p>
        </div>

        <div className="pt-3 border-t border-[var(--border)]">
          <div className="flex items-center justify-between gap-3">
            <div className="min-w-0">
              <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
                Project mode
              </label>
              <p className="mt-0.5 text-[10px] text-[var(--muted-foreground)]">
                Turn this workspace into a project with a goal and a
                Kanban task board.
              </p>
            </div>
            <Switch
              checked={workspace.isProject ?? false}
              onCheckedChange={(checked) =>
                setWorkspaceProjectConfig(workspace.id, { isProject: checked })
              }
              aria-label="Toggle project mode"
            />
          </div>

          {workspace.isProject && (
            <div className="mt-3">
              <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
                Goal
              </label>
              <Textarea
                value={workspace.goal ?? ""}
                onChange={(e) =>
                  setWorkspaceProjectConfig(workspace.id, { goal: e.target.value })
                }
                placeholder="What is this project trying to accomplish? The AI can break this into tasks."
                className="mt-1 text-xs resize-y min-h-[80px]"
                rows={4}
              />
            </div>
          )}

          {workspace.isProject && (
            <MilestonesEditor workspace={workspace} />
          )}
        </div>

        <div
          ref={mcpRef}
          id="workspace-settings-mcp"
          className="pt-3 border-t border-[var(--border)] scroll-mt-5"
        >
          <WorkspaceMcpSection workspaceId={workspace.id} />
        </div>

        <div className="pt-3 border-t border-[var(--border)]">
          <ScheduleSection workspaceId={workspace.id} />
        </div>

        <div className="pt-2 border-t border-[var(--border)] grid grid-cols-2 gap-3 text-[11px] text-[var(--muted-foreground)]">
          <div>
            <div className="uppercase tracking-wide text-[10px] font-medium">Created</div>
            <div className="mt-0.5">{safeFormat(workspace.createdAt)}</div>
          </div>
          <div>
            <div className="uppercase tracking-wide text-[10px] font-medium">Updated</div>
            <div className="mt-0.5">{safeFormat(workspace.updatedAt)}</div>
          </div>
        </div>
      </div>
    </>
  )
}

/**
 * Tiny editor for `workspace.milestones` — title (required) + optional
 * ISO date, with add/remove/reorder-not-yet. Phase 5: milestones are
 * informational (no card linkage), so this is a flat list, not a join.
 */
function MilestonesEditor({ workspace }: { workspace: Workspace }) {
  const setWorkspaceProjectConfig = useStore(
    (s) => s.setWorkspaceProjectConfig
  )
  const milestones = workspace.milestones ?? []
  const [draftTitle, setDraftTitle] = useState("")
  const [draftDate, setDraftDate] = useState("")

  const update = (next: typeof milestones) =>
    setWorkspaceProjectConfig(workspace.id, { milestones: next })

  const addMilestone = () => {
    const title = draftTitle.trim()
    if (!title) return
    const next = [
      ...milestones,
      draftDate ? { title, dueDate: draftDate } : { title },
    ]
    update(next)
    setDraftTitle("")
    setDraftDate("")
  }

  const removeMilestone = (i: number) => {
    update(milestones.filter((_, idx) => idx !== i))
  }

  return (
    <div className="mt-3">
      <label className="text-[10px] uppercase tracking-wide text-[var(--muted-foreground)] font-medium">
        Milestones
      </label>
      <div className="mt-1 space-y-1">
        {milestones.map((m, i) => (
          <div
            key={i}
            className="flex items-center gap-2 rounded border border-[var(--border)] px-2 py-1"
          >
            <span className="flex-1 min-w-0 text-xs truncate">{m.title}</span>
            {m.dueDate && (
              <span className="text-[10px] tabular-nums text-[var(--muted-foreground)] shrink-0">
                {m.dueDate}
              </span>
            )}
            <button
              type="button"
              onClick={() => removeMilestone(i)}
              aria-label={`Remove milestone "${m.title}"`}
              className="shrink-0 text-[var(--muted-foreground)] hover:text-[var(--destructive)] text-xs"
            >
              ×
            </button>
          </div>
        ))}
        <div className="flex items-center gap-1.5">
          <Input
            value={draftTitle}
            onChange={(e) => setDraftTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault()
                addMilestone()
              }
            }}
            placeholder="Milestone title"
            className="flex-1 h-7 text-xs"
          />
          <Input
            type="date"
            value={draftDate}
            onChange={(e) => setDraftDate(e.target.value)}
            className="h-7 text-xs w-[130px]"
            aria-label="Milestone due date"
          />
          <button
            type="button"
            onClick={addMilestone}
            disabled={!draftTitle.trim()}
            aria-label="Add milestone"
            className="shrink-0 h-7 px-2 text-xs rounded border border-[var(--border)] hover:bg-[var(--accent)]/50 disabled:opacity-40"
          >
            Add
          </button>
        </div>
      </div>
    </div>
  )
}

function safeFormat(d: Date | string): string {
  try {
    return format(new Date(d), "MMM d, yyyy · h:mm a")
  } catch {
    return ""
  }
}
