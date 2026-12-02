/**
 * The agent a chat runs on (harness trials wave 3, H2): which harness
 * agent-py runs a turn with. The browser never knows what runs behind an id
 * (Q8) — it offers what agent-py lists for the chosen model (`GET
 * /v1/models` → `agents`, loaded into `@/shared/served-models`), keeps the
 * choice per chat (`Conversation.runAgent`), and sends a non-standard one as
 * `forwardedProps.agent`. A chat whose agent isn't offered for its model
 * (the model was switched, the deploy changed) runs `standard`, with a
 * note, but keeps its choice: it is back once the model offers it again
 * (H27 — the model is one setting for every chat, the agent is per chat,
 * so one chat's model switch must not wipe another's agent).
 *
 * Pure; reads the served list.
 */

import { AUTO_MODEL_ID, ROUTING_CONFIG } from "./models"
import { servedModels } from "./served-models"

/** The default agent: today's native harness. Absent means this. */
export const STANDARD_AGENT = "standard"

const LABELS: Readonly<Record<string, string>> = {
  standard: "Standard",
  deep: "Deep agent",
  "claude-sdk": "Claude SDK",
}

/** The picker's name for an agent id; an id it doesn't know shows as-is. */
export function agentLabel(id: string): string {
  return LABELS[id] ?? id
}

/** The agents a run on `modelId` may name here, `standard` first. Until
 *  agent-py's list arrives (or for a model it doesn't list): `standard`
 *  only. `auto`: what both models of the routing pair offer. */
export function agentsForModel(modelId: string): readonly string[] {
  if (modelId === AUTO_MODEL_ID) {
    if (!ROUTING_CONFIG) return [STANDARD_AGENT]
    const weak = agentsForModel(ROUTING_CONFIG.weak)
    return agentsForModel(ROUTING_CONFIG.strong).filter((a) => weak.includes(a))
  }
  return servedModels()?.agents.get(modelId) ?? [STANDARD_AGENT]
}

/** What a run on `modelId` sends as `forwardedProps.agent` for a chat
 *  whose agent is `chosen`: nothing for `standard` (absent means it), nor
 *  for an agent the model doesn't offer here — that run goes on `standard`
 *  (the guard says so, `agentSwitchFor`). Before agent-py's list is known
 *  the choice is sent as is: agent-py refuses it if it can't run it. */
export function agentForRun(chosen: string | undefined, modelId: string): string | undefined {
  if (!chosen || chosen === STANDARD_AGENT) return undefined
  if (!servedModels()) return chosen
  return agentsForModel(modelId).includes(chosen) ? chosen : undefined
}

/** `standard` when the chat's agent isn't offered for `modelId` on this
 *  deploy — what its runs use meanwhile — else null. The choice itself is
 *  kept (H27). Until agent-py's list arrives nothing changes: the agent
 *  may well be served. */
export function agentSwitchFor(chosen: string | undefined, modelId: string): string | null {
  if (!chosen || chosen === STANDARD_AGENT) return null
  if (!servedModels()) return null
  return agentsForModel(modelId).includes(chosen) ? null : STANDARD_AGENT
}

/** The agent the menu shows and the chat's runs use: its choice, or
 *  `standard` while the model doesn't offer it here (H27). */
export function effectiveAgent(chosen: string | undefined, modelId: string): string {
  return agentSwitchFor(chosen, modelId) ?? chosen ?? STANDARD_AGENT
}

/** The note while a chat's agent isn't offered (its choice is kept). */
export function agentSwitchNote(from: string): string {
  return `${agentLabel(from)} isn't available for this model here. Running ${agentLabel(STANDARD_AGENT)} for now.`
}
