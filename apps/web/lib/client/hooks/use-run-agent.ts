"use client"
import "client-only"

/**
 * The chat's agent (harness trials wave 3, H2): the Agent menu's choices for
 * the chat model, and the note when the chat's agent isn't offered for it —
 * its runs use Standard meanwhile, but the choice is kept and comes back
 * with a model that offers it (H27). The rules are `@/shared/run-agents`;
 * the choice is stored per chat (`Conversation.runAgent`).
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
 * Once the store has hydrated and agent-py's list is known, say so (a toast,
 * once per chat / agent / model) when the active chat's agent isn't offered
 * for `model` here: its runs use Standard meanwhile (`agentForRun`). The
 * stored choice is NOT changed (H27). `paused` (Task mode: tasks always run
 * Standard, H3) says nothing.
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
    const note = `${conversationId}:${runAgent}→${next}@${model}`
    if (lastNote.current === note) return
    lastNote.current = note
    toast.info(agentSwitchNote(runAgent))
  }, [conversationId, runAgent, model, hydrated, paused, served])
}
