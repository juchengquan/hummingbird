"use client"

import { useMemo, useState } from "react"
import { Plus, Search, Sparkles } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { SkillsDialog } from "@/components/panels/skills-dialog"
import { useStore } from "@/client/hooks/use-store"
import { skillsTabItems, type SkillsTabItem } from "@/shared/skills/skills-tab-items"
import { cn } from "@/shared/utils"

/** The Skills tab's one-line job (docs/PLAN-right-rail.md R6). */
export const SKILLS_EXPLANATION = "Standing instructions the AI follows in this workspace."

/** How many of the active workspace's skills are on (the rail's badge). */
export function useSkillsOnCount(): number {
  return useStore(
    (s) =>
      s.userSkills.filter(
        (k) => k.workspaceId === s.activeWorkspaceId && k.enabled && !k.deletedAt
      ).length
  )
}

/**
 * "Skills" tab in the right activity bar (docs/PLAN-right-rail.md R4): the
 * workspace's user skills (SKILL.md), each with its on/off switch. An
 * enabled skill's instructions join every chat's system prompt in this
 * workspace (`withUserSkillInstructions`). New skill… and a skill's name
 * open the `/skills` dialog on its form. Skills a connected MCP server
 * offers (R5) will join this list as another source, later.
 */
export function SkillsTab() {
  const activeWorkspaceId = useStore((s) => s.activeWorkspaceId)
  const userSkills = useStore((s) => s.userSkills)
  const setUserSkillEnabled = useStore((s) => s.setUserSkillEnabled)

  const [query, setQuery] = useState("")
  const all = useMemo(
    () => skillsTabItems(userSkills, activeWorkspaceId),
    [userSkills, activeWorkspaceId]
  )
  const shown = useMemo(
    () => (query.trim() ? skillsTabItems(userSkills, activeWorkspaceId, query) : all),
    [all, userSkills, activeWorkspaceId, query]
  )
  const onCount = all.filter((i) => i.enabled).length

  // Each opening remounts the dialog (`key`) so it starts on its form.
  const [dialog, setDialog] = useState<{
    n: number
    start: { kind: "new" } | { kind: "edit"; skillId: string }
  } | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const openDialog = (start: { kind: "new" } | { kind: "edit"; skillId: string }) => {
    setDialog((d) => ({ n: (d?.n ?? 0) + 1, start }))
    setDialogOpen(true)
  }

  if (!activeWorkspaceId) {
    return (
      <div className="flex-1 flex items-center justify-center p-6 text-sm text-[var(--muted-foreground)]">
        No active workspace.
      </div>
    )
  }

  const newSkill = (
    <Button
      type="button"
      variant="outline"
      size="xs"
      onClick={() => openDialog({ kind: "new" })}
      className="text-[11px]"
    >
      <Plus size={12} />
      New skill…
    </Button>
  )

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* The tab's one job, then the way to add one. */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 border-b border-[var(--border)]">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-xs font-medium text-[var(--foreground)]">Skills</h2>
          {all.length > 0 && (
            <span className="text-[10px] text-[var(--muted-foreground)] tabular-nums shrink-0">
              {onCount} of {all.length} on
            </span>
          )}
        </div>
        <p className="mt-0.5 text-[11px] text-[var(--muted-foreground)]">
          {SKILLS_EXPLANATION}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">{newSkill}</div>
      </div>

      {all.length > 0 && (
        <div className="shrink-0 px-3 py-2 border-b border-[var(--border)]">
          <div className="relative">
            <Search
              size={12}
              className="absolute left-2 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search skills"
              aria-label="Search skills"
              className="h-7 pl-7 text-xs"
            />
          </div>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-3">
        {all.length === 0 ? (
          <p className="text-[11px] text-[var(--muted-foreground)]">
            No skills yet. Write one (or paste a SKILL.md) and it applies to
            every chat in this workspace while it&apos;s on.
          </p>
        ) : shown.length === 0 ? (
          <p className="text-[11px] text-[var(--muted-foreground)]">
            No skills match.
          </p>
        ) : (
          <ul className="space-y-1.5" aria-label="Skills">
            {shown.map((item) => (
              <SkillItemRow
                key={item.key}
                item={item}
                onToggle={(on) => setUserSkillEnabled(item.skillId, on)}
                onEdit={() => openDialog({ kind: "edit", skillId: item.skillId })}
              />
            ))}
          </ul>
        )}
      </div>

      {dialog && (
        <SkillsDialog
          key={dialog.n}
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          start={dialog.start}
        />
      )}
    </div>
  )
}

function SkillItemRow({
  item,
  onToggle,
  onEdit,
}: {
  item: SkillsTabItem
  onToggle: (on: boolean) => void
  onEdit: () => void
}) {
  return (
    <li
      data-skill={item.skillId}
      className={cn(
        "flex items-center gap-2 rounded-md border border-[var(--border)] px-3 py-2",
        !item.enabled && "opacity-60"
      )}
    >
      <Sparkles size={16} className="shrink-0 text-[var(--muted-foreground)]" />
      <button
        type="button"
        onClick={onEdit}
        title={`Edit ${item.name}`}
        className="flex-1 min-w-0 text-left rounded focus:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)]"
      >
        <span className="block text-sm font-medium truncate">{item.name}</span>
        {item.description ? (
          <span className="block text-[10px] text-[var(--muted-foreground)] truncate">
            {item.description}
          </span>
        ) : !item.hasInstructions ? (
          <span className="block text-[10px] text-[var(--muted-foreground)] italic">
            No instructions yet
          </span>
        ) : null}
      </button>
      <Switch
        checked={item.enabled}
        onCheckedChange={onToggle}
        aria-label={`${item.enabled ? "Disable" : "Enable"} ${item.name}`}
        className="shrink-0"
      />
    </li>
  )
}
