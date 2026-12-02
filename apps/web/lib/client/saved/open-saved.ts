import "client-only"

import { toast } from "sonner"

import { useStore } from "@/client/hooks/use-store"
import type { SavedFilter } from "@/shared/saved-items"

/**
 * Open the right rail on the Saved tab (docs/PLAN-right-rail.md, wave 2),
 * on a filter, optionally bringing one item into view (the tab scrolls to
 * it and expands an explained note). What a "Saved" toast's action and the
 * places that once opened the Notes / Artifacts / Pins tabs call.
 */
export function openSavedTab(opts: { filter?: SavedFilter; focusId?: string } = {}): void {
  const s = useStore.getState()
  s.setSavedFilter(opts.filter ?? "all")
  s.setSavedFocusId(opts.focusId ?? null)
  s.setResourcesSidebarTab("saved")
  s.setResourcesSidebarOpen(true)
}

/** Scroll a chat message into view once the chat has rendered it (it may
 *  have just mounted from a conversation switch): retried for ~1 s. */
function scrollToMessageWhenShown(messageId: string): void {
  let tries = 0
  const attempt = () => {
    const el = document.getElementById(`chat-message-${messageId}`)
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" })
      return
    }
    tries += 1
    if (tries < 60) requestAnimationFrame(attempt)
    else toast.error("Message not found")
  }
  requestAnimationFrame(attempt)
}

/**
 * "from <chat>": open the chat a saved item came from, at its message when
 * it is anchored to one.
 */
export function openSavedItemSource(conversationId: string, messageId: string | null): void {
  const s = useStore.getState()
  const conv = s.conversations.find((c) => c.id === conversationId)
  if (!conv) {
    toast.error("That chat no longer exists")
    return
  }
  if (s.activeConversationId !== conversationId) s.setActiveConversation(conversationId)
  if (s.activeView !== "chat") s.setActiveView("chat")
  if (messageId && conv.messages.some((m) => m.id === messageId)) {
    scrollToMessageWhenShown(messageId)
  }
}
