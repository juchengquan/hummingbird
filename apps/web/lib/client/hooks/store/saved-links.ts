import "client-only"

import { pruneSavedLinks } from "@/shared/saved-items"
import type { Conversation } from "@/shared/types"

/**
 * The cascade when a saved item (an artifact or a note) is deleted: every
 * chat that used it (**Use in chat**, `Conversation.savedItemIds`) loses
 * the link. Returns `{}` when no chat held it, so the `conversations` array
 * keeps its identity for selectors that subscribe to it whole.
 */
export function stripSavedLinks(
  conversations: Conversation[],
  itemId: string,
): { conversations?: Conversation[] } {
  const holds = (c: Conversation) =>
    (c.savedItemIds ?? []).includes(itemId) || (c.selectedSavedItemIds ?? []).includes(itemId)
  if (!conversations.some(holds)) return {}
  return {
    conversations: conversations.map((c) =>
      holds(c) ? pruneSavedLinks(c, (id) => id !== itemId) : c,
    ),
  }
}
