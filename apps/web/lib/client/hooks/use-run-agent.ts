"use client"
import "client-only"

/**
 * The chat's agent (harness trials wave 3, H2): the Agent menu's choices for
 * the chat model, and the fallback when the chat's agent isn't offered for it
 * — switched to Standard with a note, as `useModelBackendGuard` switches an
 * unserved model. The rules are `@/shared/run-agents`; the choice is stored
 * per chat (`Conversation.runAgent`).
 */

import { useEffect, useRef } from "react"
import { toast } from "sonner"

import { useStore } from "@/client/hooks/use-store"
import { agentSwitchFor, agentSwitchNote, agentsForModel } from "@/shared/run-agents"

import { useServedModels } from "./use-served-models"

/** The agents the Agent menu offers for `model` (re-renders when agent-py's
 *  list arrives). The menu shows only when there is more than one. */
export function useAgentsForModel(model: string): readonly string[] {
  useServedModels()
  return agentsForModel(model)
}

/**
 * Switch the active chat's agent to Standard once the store has hydrated and
 * agent-py's list is known, when its model (`model`) doesn't offer it here,
 * with a toast. `paused` (Task mode: tasks always run Standard, H3) leaves
 * the choice alone.
 */
export function useRunAgentGuard(model: string, hydrated: boolean, paused = false): void {
  const conversationId = useStore((s) => s.activeConversationId)
  const runAgent = useStore(
    (s) => s.conversations.find((c) => c.id === s.activeConversationId)?.runAgent,
  )
  const served = useServedModels()
  const lastNote = useRef<string | null>(null)
  useEffect(() => {
    if (!hydrated || paused || !conversationId) return
    const next = agentSwitchFor(runAgent, model)
    if (!next || !runAgent) {
      lastNote.current = null
      return
    }
    useStore.getState().setConversationRunAgent(conversationId, next)
    const note = `${conversationId}:${runAgent}→${next}@${model}`
    if (lastNote.current === note) return
    lastNote.current = note
    toast.info(agentSwitchNote(runAgent))
  }, [conversationId, runAgent, model, hydrated, paused, served])
}
