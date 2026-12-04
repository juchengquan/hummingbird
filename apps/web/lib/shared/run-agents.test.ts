/**
 * Harness trials wave 3 (H2): the agent a chat runs on. agent-py lists the
 * agents each model can run here (`GET /v1/models` → `agents`); the browser
 * offers them, sends any but `native` as `forwardedProps.agent`, and falls
 * back to `native` when the chat's agent isn't offered for its model.
 * H38 (wave 9): `standard`, the native agent's id before, is read as `native`.
 */
import { afterEach, describe, expect, test } from "bun:test"

import { AUTO_MODEL_ID, ROUTING_CONFIG } from "./models"
import {
  agentForRun,
  canonicalAgent,
  agentLabel,
  agentSwitchFor,
  agentSwitchNote,
  agentsForModel,
  effectiveAgent,
  NATIVE_AGENT,
} from "./run-agents"
import { parseServedModels, setServedModels } from "./served-models"

const SONNET = "anthropic/claude-sonnet-4.6"
const HAIKU = "anthropic/claude-haiku-4.5"

function serve(agents: Record<string, string[]>, auto = true): void {
  setServedModels(
    parseServedModels({
      models: Object.entries(agents).map(([id, a]) => ({ id, tasks: true, agents: a })),
      defaultModel: HAIKU,
      auto,
    }),
  )
}

afterEach(() => setServedModels(null))

describe("agentsForModel", () => {
  test("follows /v1/models, native first", () => {
    serve({ [SONNET]: ["native", "deep"], [HAIKU]: ["native"] })
    expect(agentsForModel(SONNET)).toEqual(["native", "deep"])
    expect(agentsForModel(HAIKU)).toEqual(["native"])
  })

  test("native only until the list arrives, and for a model it doesn't list", () => {
    expect(agentsForModel(SONNET)).toEqual([NATIVE_AGENT])
    serve({ [SONNET]: ["native", "deep"] })
    expect(agentsForModel("openai/gpt-5.5")).toEqual(["native"])
  })

  test("auto offers what both models of the routing pair offer", () => {
    expect(ROUTING_CONFIG).not.toBeNull()
    serve({
      [ROUTING_CONFIG!.strong]: ["native", "deep", "claude-sdk"],
      [ROUTING_CONFIG!.weak]: ["native", "claude-sdk"],
    })
    expect(agentsForModel(AUTO_MODEL_ID)).toEqual(["native", "claude-sdk"])
  })
})

describe("agentForRun — what the run sends as forwardedProps.agent", () => {
  test("nothing for native, or for an agent the model doesn't offer", () => {
    serve({ [SONNET]: ["native", "stub-alt"], [HAIKU]: ["native"] })
    expect(agentForRun(undefined, SONNET)).toBeUndefined()
    expect(agentForRun("native", SONNET)).toBeUndefined()
    expect(agentForRun("stub-alt", HAIKU)).toBeUndefined()
    expect(agentForRun("stub-alt", SONNET)).toBe("stub-alt")
  })

  test("before the list is known the choice is sent as is (agent-py refuses what it can't run)", () => {
    expect(agentForRun("stub-alt", HAIKU)).toBe("stub-alt")
    expect(agentForRun("native", HAIKU)).toBeUndefined()
  })
})

describe("agentSwitchFor — the per-chat fallback", () => {
  test("an agent the model doesn't offer falls back to native", () => {
    serve({ [SONNET]: ["native", "deep"], [HAIKU]: ["native"] })
    expect(agentSwitchFor("deep", HAIKU)).toBe(NATIVE_AGENT)
    expect(agentSwitchFor("deep", SONNET)).toBeNull()
    expect(agentSwitchFor(undefined, HAIKU)).toBeNull()
    expect(agentSwitchFor("native", HAIKU)).toBeNull()
  })

  test("keeps the choice until the list is known", () => {
    expect(agentSwitchFor("deep", HAIKU)).toBeNull()
  })

  test("says what runs meanwhile", () => {
    expect(agentSwitchNote("deep")).toBe(
      "Deep Agents (LangChain) isn't available for this model here. Running Native for now.",
    )
  })
})

describe("effectiveAgent — what the menu shows and the runs use (H27)", () => {
  test("the chat's choice where the model offers it, native meanwhile where it doesn't", () => {
    serve({ [SONNET]: ["native", "deep"], [HAIKU]: ["native"] })
    expect(effectiveAgent("deep", SONNET)).toBe("deep")
    expect(effectiveAgent("deep", HAIKU)).toBe(NATIVE_AGENT)
    expect(effectiveAgent(undefined, SONNET)).toBe(NATIVE_AGENT)
  })

  test("before the list is known, the choice", () => {
    expect(effectiveAgent("deep", HAIKU)).toBe("deep")
  })
})

test("labels: the known agents by name, anything else by its id", () => {
  expect(agentLabel("native")).toBe("Native")
  expect(agentLabel("deep")).toBe("Deep Agents (LangChain)")
  expect(agentLabel("claude-sdk")).toBe("Claude Agent SDK")
  expect(agentLabel("stub-alt")).toBe("stub-alt")
})

describe("the former id `standard` (H38)", () => {
  test("is the native agent", () => {
    expect(NATIVE_AGENT).toBe("native")
    expect(canonicalAgent("standard")).toBe("native")
    expect(canonicalAgent("deep")).toBe("deep")
    expect(agentLabel("standard")).toBe("Native")
  })

  test("a chat saved on it sends nothing and shows Native", () => {
    serve({ [SONNET]: ["native", "deep"], [HAIKU]: ["native"] })
    expect(agentForRun("standard", HAIKU)).toBeUndefined()
    expect(agentSwitchFor("standard", HAIKU)).toBeNull()
    expect(effectiveAgent("standard", SONNET)).toBe("native")
  })

  test("an older agent-py listing it is read as native", () => {
    serve({ [SONNET]: ["standard", "deep"], [HAIKU]: ["standard"] })
    expect(agentsForModel(SONNET)).toEqual(["native", "deep"])
    expect(agentsForModel(HAIKU)).toEqual(["native"])
    expect(agentForRun("deep", SONNET)).toBe("deep")
  })
})

describe("parseServedModels — agents", () => {
  test("a model without agents (an older agent-py) runs native only", () => {
    const s = parseServedModels({ models: [{ id: SONNET, tasks: true }], defaultModel: SONNET, auto: false })!
    expect(s.agents.get(SONNET)).toEqual(["native"])
  })

  test("malformed agents make the list unreadable", () => {
    for (const agents of ["deep", [1], [""]]) {
      expect(
        parseServedModels({ models: [{ id: SONNET, tasks: true, agents }], defaultModel: SONNET, auto: false }),
      ).toBeNull()
    }
  })
})
