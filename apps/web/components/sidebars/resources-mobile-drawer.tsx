"use client"

import { cn } from "@/shared/utils"
import { SKILLS } from "@/shared/skills/registry"
import { resolveSkill } from "@/shared/skills/types"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import {
  useStore,
  useActiveConversation,
  useActiveWorkspace,
  useConversationNotes,
  useConversationArtifacts,
  useConversationPinnedExplanations,
  useWorkspaceProjectTasks,
} from "@/client/hooks/use-store"
import { ChatResourcesPanel } from "@/components/panels/chat-resources-panel"
import { useSourcesCount } from "@/components/panels/sources-tab"
import { ALL_RAIL_TABS, PROJECT_TAB } from "@/components/sidebars/resources"

/**
 * Mobile counterpart to <ResourcesSidebar/>. Desktop renders the
 * activity-bar layout (hidden lg:flex); below `lg` users get a slide-in
 * Sheet triggered from the chat header.
 *
 * Tab selection comes from the same store key (`resourcesSidebarTab`),
 * so picking a tab on desktop and shrinking to mobile lands you on the
 * same content. Open/close state is local to the trigger — drawers
 * shouldn't persist open across reloads, that's modal behaviour. The tabs
 * are the rail's own list (PLAN-right-rail D2).
 */

interface ResourcesMobileDrawerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ResourcesMobileDrawer({
  open,
  onOpenChange,
}: ResourcesMobileDrawerProps) {
  const tab = useStore((s) => s.resourcesSidebarTab)
  const setTab = useStore((s) => s.setResourcesSidebarTab)
  const sourcesCount = useSourcesCount()
  const notesCount = useConversationNotes().length
  const artifactsCount = useConversationArtifacts().length
  const pinsCount = useConversationPinnedExplanations().length
  const projectTasksCount = useWorkspaceProjectTasks().length
  const workspace = useActiveWorkspace()
  const conversation = useActiveConversation()
  const skillsActive = SKILLS.filter((s) =>
    resolveSkill(s, workspace?.skillPrefs, conversation?.skillPrefs)
  ).length

  const tabs = workspace?.isProject ? [PROJECT_TAB, ...ALL_RAIL_TABS] : ALL_RAIL_TABS

  const counts: Record<typeof tab, number> = {
    sources: sourcesCount,
    notes: notesCount,
    artifacts: artifactsCount,
    pins: pinsCount,
    skills: skillsActive,
    project: projectTasksCount,
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-[88%] sm:max-w-sm p-0 gap-0">
        <SheetHeader className="px-3 py-2 border-b border-[var(--border)]">
          <SheetTitle className="text-sm font-medium">Resources</SheetTitle>
        </SheetHeader>

        {/* Tab strip — only used by the mobile drawer. The desktop sidebar
            uses the activity bar in <ResourcesSidebar/>. Icon over label so
            up to six tabs fit a phone; it scrolls rather than widen the
            sheet if they ever don't. */}
        <div className="shrink-0 flex overflow-x-auto border-b border-[var(--border)]">
          {tabs.map(({ id, label, Icon }) => {
            const active = tab === id
            const count = counts[id]
            return (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                aria-label={label}
                aria-pressed={active}
                className={cn(
                  "relative flex-1 min-w-12 inline-flex flex-col items-center justify-center gap-0.5 px-1 py-1.5 text-[10px] font-medium transition-colors",
                  active
                    ? "text-[var(--foreground)] border-b-2 border-[var(--primary)] -mb-px"
                    : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
                )}
              >
                <span className="relative">
                  <Icon size={14} />
                  {count > 0 && (
                    <span className="absolute -top-1 left-full ml-0.5 text-[9px] leading-none text-[var(--muted-foreground)] tabular-nums">
                      {count > 99 ? "99+" : count}
                    </span>
                  )}
                </span>
                {label}
              </button>
            )
          })}
        </div>

        <div className="flex-1 min-h-0 overflow-hidden">
          <ChatResourcesPanel />
        </div>
      </SheetContent>
    </Sheet>
  )
}
