/**
 * The right rail's Saved tab on the real stack (docs/PLAN-right-rail.md,
 * wave 2): signed in, an explained note (Explain → Pin) and a Use in chat
 * link sync to migration 0053's columns — `notes.kind`,
 * `conversations.saved_item_ids` / `selected_saved_item_ids` — read back
 * through PostgREST as the user, and the next turn reaches agent-py with
 * the note's text.
 */
import { expect, test, type Page } from "./guard"

import { STORE_VERSION } from "../apps/web/lib/client/hooks/store/migrate"

const SUPA = "http://127.0.0.1:54871"
const AGENT = "http://127.0.0.1:8171"
const { LIVE_ANON: ANON } = process.env as Record<string, string>
const composer = (p: Page) => p.getByPlaceholder("Ask me anything!")

/** A fresh account, signed in, its workspace a uuid so it syncs. Returns its access token. */
async function signedIn(page: Page): Promise<string> {
  const r = await fetch(`${SUPA}/auth/v1/signup`, {
    method: "POST",
    headers: { apikey: ANON, "content-type": "application/json" },
    body: JSON.stringify({ email: `${crypto.randomUUID()}@example.test`, password: crypto.randomUUID() }),
  })
  const s = await r.json()
  const raw = "base64-" + Buffer.from(JSON.stringify(s)).toString("base64url")
  await page.context().addCookies([{ name: "sb-127-auth-token", value: raw, domain: "127.0.0.1", path: "/" }])
  const id = crypto.randomUUID(), now = new Date().toISOString()
  const seed = { workspaces: [{ id, name: "Saved", createdAt: now, updatedAt: now }], activeWorkspaceId: id, conversations: [] }
  await page.addInitScript(({ seed, version }) => {
    if (localStorage.getItem("e2e-seeded")) return
    localStorage.setItem("hummingbird-storage", JSON.stringify({ state: seed, version }))
    localStorage.setItem("e2e-seeded", "1")
  }, { seed, version: STORE_VERSION })
  return s.access_token as string
}

/** Rows of `table` the user can read, through PostgREST (RLS applies). */
async function rows(token: string, table: string, select: string): Promise<Record<string, unknown>[]> {
  const r = await fetch(`${SUPA}/rest/v1/${table}?select=${select}`, {
    headers: { apikey: ANON, authorization: `Bearer ${token}` },
  })
  expect(r.ok).toBe(true)
  return r.json()
}

async function railTab(page: Page, name: string) {
  const tab = page.getByRole("button", { name, exact: true })
  if ((await tab.getAttribute("aria-pressed")) !== "true") await tab.click()
  await expect(tab).toHaveAttribute("aria-pressed", "true")
}

test("signed in: an explained note and Use in chat sync to 0053's columns", async ({ page }) => {
  const token = await signedIn(page)
  await page.goto("/")
  await page.getByRole("button", { name: "Account menu" }).waitFor()
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
  await composer(page).fill("saved live hello")
  await composer(page).press("Enter")
  const answer = page.locator("[data-selection-scope]").last()
  await expect(answer.getByText("ok", { exact: true })).toBeVisible()
  const messageId = (await answer.getAttribute("data-selection-scope"))!.slice("message-".length)

  // Explain → Pin: an explained note, anchored to the answer.
  await answer.getByText("ok", { exact: true }).selectText()
  await page.getByRole("toolbar", { name: "Selection actions" }).getByRole("button", { name: /Explain/ }).click()
  const popover = page.getByRole("dialog", { name: "Explanation" })
  await expect(popover.getByRole("button", { name: "Copy" })).toBeVisible()
  await popover.getByRole("button", { name: /Pin/ }).click()
  await expect
    .poll(() => rows(token, "notes", "kind,message_id,body"), { timeout: 30_000 })
    .toEqual([expect.objectContaining({ kind: "explained", message_id: messageId, body: expect.stringMatching(/^> ok/) })])

  // Use in chat: the conversation row carries the link, ticked.
  await railTab(page, "Saved")
  const card = page.locator('li[data-saved-kind="explained"]')
  await card.getByRole("button", { name: /^Use .* in chat$/ }).click()
  const [{ id: noteId }] = await rows(token, "notes", "id")
  await expect
    .poll(async () => (await rows(token, "conversations", "saved_item_ids,selected_saved_item_ids")).at(0))
    .toEqual({ saved_item_ids: [noteId], selected_saved_item_ids: [noteId] })

  // The next turn takes the note to agent-py as an inline file.
  const started = page.waitForRequest((req) => req.url() === `${AGENT}/v1/runs` && req.method() === "POST")
  await composer(page).fill("use the note")
  await composer(page).press("Enter")
  const body = (await started).postDataJSON() as { forwardedProps?: { attachments?: { kind: string; text?: string }[] } }
  expect(body.forwardedProps?.attachments).toEqual([
    expect.objectContaining({ kind: "inlineFile", text: expect.stringMatching(/^> ok/) }),
  ])
  await expect(page.locator("[data-selection-scope]")).toHaveCount(2)

  // Untick it in Sources: the row stays, the tick goes, in the cloud too.
  await railTab(page, "Sources")
  await page.locator('li[data-source-lane="saved"] [aria-pressed]').click()
  await expect
    .poll(async () => (await rows(token, "conversations", "saved_item_ids,selected_saved_item_ids")).at(0))
    .toEqual({ saved_item_ids: [noteId], selected_saved_item_ids: [] })
})
