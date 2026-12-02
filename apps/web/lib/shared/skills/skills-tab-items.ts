/**
 * The right rail's Skills tab as pure data (docs/PLAN-right-rail.md R4):
 * the skills a workspace's chats follow, in the order the tab lists them.
 *
 * Today every item is a user skill (SKILL.md) written in this workspace.
 * Skills offered by an MCP server (R5, SEP-2640) come later as another
 * `source`, shown "from <server>" and toggled their own way, so nothing
 * here assumes a single source.
 */

import type { UserSkill } from "./user-skill-types"

export type SkillsTabSource = { kind: "workspace" }

export interface SkillsTabItem {
  /** Unique across sources. */
  key: string
  name: string
  description: string
  enabled: boolean
  /** Whether its instructions reach the system prompt when it is on
   *  (`composeUserSkillInstructions` skips an empty body). */
  hasInstructions: boolean
  source: SkillsTabSource
  /** The user skill behind the item (its id for the switch and edit). */
  skillId: string
}

/** The active workspace's live user skills, by name; a search narrows
 *  them by name or description. */
export function skillsTabItems(
  skills: readonly UserSkill[],
  workspaceId: string | null | undefined,
  query = "",
): SkillsTabItem[] {
  if (!workspaceId) return []
  const q = query.trim().toLowerCase()
  return skills
    .filter((s) => s.workspaceId === workspaceId && !s.deletedAt)
    .filter(
      (s) =>
        !q ||
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q),
    )
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((s) => ({
      key: `workspace:${s.id}`,
      name: s.name,
      description: s.description,
      enabled: s.enabled,
      hasInstructions: s.body.trim() !== "",
      source: { kind: "workspace" },
      skillId: s.id,
    }))
}
