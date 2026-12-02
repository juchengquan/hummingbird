import { describe, expect, test } from "bun:test"

import { skillsTabItems } from "./skills-tab-items"
import type { UserSkill } from "./user-skill-types"

const at = new Date("2026-01-01T00:00:00Z")
const skill = (over: Partial<UserSkill>): UserSkill => ({
  id: "s",
  workspaceId: "w1",
  name: "Skill",
  description: "",
  whenToUse: "",
  body: "Do the thing.",
  enabled: true,
  createdAt: at,
  updatedAt: at,
  ...over,
})

describe("skillsTabItems", () => {
  const skills = [
    skill({ id: "b", name: "Reviewer", description: "Reviews diffs" }),
    skill({ id: "a", name: "Brief", enabled: false, body: "  " }),
    skill({ id: "c", name: "Elsewhere", workspaceId: "w2" }),
    skill({ id: "d", name: "Deleted", deletedAt: at }),
  ]

  test("the workspace's live skills, by name, each from this workspace", () => {
    expect(skillsTabItems(skills, "w1")).toEqual([
      {
        key: "workspace:a",
        name: "Brief",
        description: "",
        enabled: false,
        hasInstructions: false,
        source: { kind: "workspace" },
        skillId: "a",
      },
      {
        key: "workspace:b",
        name: "Reviewer",
        description: "Reviews diffs",
        enabled: true,
        hasInstructions: true,
        source: { kind: "workspace" },
        skillId: "b",
      },
    ])
  })

  test("no workspace: nothing", () => {
    expect(skillsTabItems(skills, null)).toEqual([])
  })

  test("a search matches the name or the description, any case", () => {
    expect(skillsTabItems(skills, "w1", "DIFF").map((i) => i.skillId)).toEqual(["b"])
    expect(skillsTabItems(skills, "w1", "brie").map((i) => i.skillId)).toEqual(["a"])
    expect(skillsTabItems(skills, "w1", "  ").map((i) => i.skillId)).toEqual(["a", "b"])
  })
})
