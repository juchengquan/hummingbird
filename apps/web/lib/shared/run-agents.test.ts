/**
 * Harness trials wave 3 (H2): the agent a chat runs on. agent-py lists the
 * agents each model can run here (`GET /v1/models` → `agents`); the browser
 * offers them, sends a non-standard one as `forwardedProps.agent`, and falls
 * back to `standard` when the chat's agent isn't offered for its model.
 */
import { afterEach, describe, expect, test } from "bun:test"

import { AUTO_MODEL_ID, ROUTING_CONFIG } from "./models"
import {
  agentForRun,
  agentLabel,
  agentSwitchFor,
  agentSwitchNote,
  agentsForModel,
  effectiveAgent,
  STANDARD_AGENT,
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
  test("follows /v1/models, standard first", () => {
    serve({ [SONNET]: ["standard", "deep"], [HAIKU]: ["standard"] })
    expect(agentsForModel(SONNET)).toEqual(["standard", "deep"])
    expect(agentsForModel(HAIKU)).toEqual(["standard"])
  })

  test("standard only until the list arrives, and for a model it doesn't list", () => {
    expect(agentsForModel(SONNET)).toEqual([STANDARD_AGENT])
    serve({ [SONNET]: ["standard", "deep"] })
    expect(agentsForModel("openai/gpt-5.5")).toEqual(["standard"])
  })

  test("auto offers what both models of the routing pair offer", () => {
    expect(ROUTING_CONFIG).not.toBeNull()
    serve({
      [ROUTING_CONFIG!.strong]: ["standard", "deep", "claude-sdk"],
      [ROUTING_CONFIG!.weak]: ["standard", "claude-sdk"],
    })
    expect(agentsForModel(AUTO_MODEL_ID)).toEqual(["standard", "claude-sdk"])
  })
})

describe("agentForRun — what the run sends as forwardedProps.agent", () => {
  test("nothing for standard, or for an agent the model doesn't offer", () => {
    serve({ [SONNET]: ["standard", "stub-alt"], [HAIKU]: ["standard"] })
    expect(agentForRun(undefined, SONNET)).toBeUndefined()
    expect(agentForRun("standard", SONNET)).toBeUndefined()
    expect(agentForRun("stub-alt", HAIKU)).toBeUndefined()
    expect(agentForRun("stub-alt", SONNET)).toBe("stub-alt")
  })

  test("before the list is known the choice is sent as is (agent-py refuses what it can't run)", () => {
    expect(agentForRun("stub-alt", HAIKU)).toBe("stub-alt")
    expect(agentForRun("standard", HAIKU)).toBeUndefined()
  })
})

describe("agentSwitchFor — the per-chat fallback", () => {
  test("an agent the model doesn't offer falls back to standard", () => {
    serve({ [SONNET]: ["standard", "deep"], [HAIKU]: ["standard"] })
    expect(agentSwitchFor("deep", HAIKU)).toBe(STANDARD_AGENT)
    expect(agentSwitchFor("deep", SONNET)).toBeNull()
    expect(agentSwitchFor(undefined, HAIKU)).toBeNull()
    expect(agentSwitchFor("standard", HAIKU)).toBeNull()
  })

  test("keeps the choice until the list is known", () => {
    expect(agentSwitchFor("deep", HAIKU)).toBeNull()
  })

  test("says what runs meanwhile", () => {
    expect(agentSwitchNote("deep")).toBe("Deep agent isn't available for this model here. Running Standard for now.")
  })
})

describe("effectiveAgent — what the menu shows and the runs use (H27)", () => {
  test("the chat's choice where the model offers it, standard meanwhile where it doesn't", () => {
    serve({ [SONNET]: ["standard", "deep"], [HAIKU]: ["standard"] })
    expect(effectiveAgent("deep", SONNET)).toBe("deep")
    expect(effectiveAgent("deep", HAIKU)).toBe(STANDARD_AGENT)
    expect(effectiveAgent(undefined, SONNET)).toBe(STANDARD_AGENT)
  })

  test("before the list is known, the choice", () => {
    expect(effectiveAgent("deep", HAIKU)).toBe("deep")
  })
})

test("labels: the known agents by name, anything else by its id", () => {
  expect(agentLabel("standard")).toBe("Standard")
  expect(agentLabel("deep")).toBe("Deep agent")
  expect(agentLabel("claude-sdk")).toBe("Claude SDK")
  expect(agentLabel("stub-alt")).toBe("stub-alt")
})

describe("parseServedModels — agents", () => {
  test("a model without agents (an older agent-py) runs standard only", () => {
    const s = parseServedModels({ models: [{ id: SONNET, tasks: true }], defaultModel: SONNET, auto: false })!
    expect(s.agents.get(SONNET)).toEqual(["standard"])
  })

  test("malformed agents make the list unreadable", () => {
    for (const agents of ["deep", [1], [""]]) {
      expect(
        parseServedModels({ models: [{ id: SONNET, tasks: true, agents }], defaultModel: SONNET, auto: false }),
      ).toBeNull()
    }
  })
})
