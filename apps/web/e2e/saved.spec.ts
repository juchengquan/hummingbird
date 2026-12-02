import { expect, test, type Locator, type Page } from "@playwright/test"

import { assistantBubbles, composer, sendMessage, steerRuns, type StartRunBody } from "./support/runs"
import { PHONE } from "./support/tasks-fake"

/**
 * The right rail's Saved tab (docs/PLAN-right-rail.md, wave 2): artifacts
 * and notes kept from chats in one list; Use in chat links one to this
 * chat's Sources, and each turn sends its latest text; Pin in the Explain
 * popover keeps the answer as an explained note.
 */

const EXPLANATION = "Things you kept from chats. Use in chat to give one to the AI."
/** Store v40: the version before Saved (its step is v41). */
const BEFORE_SAVED = 40

async function open(page: Page) {
  await page.goto("/")
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
}

async function railTab(page: Page, name: string) {
  const tab = page.getByRole("button", { name, exact: true })
  if ((await tab.getAttribute("aria-pressed")) !== "true") await tab.click()
  await expect(tab).toHaveAttribute("aria-pressed", "true")
}

const savedItems = (page: Page, kind?: string): Locator =>
  page.locator(kind ? `li[data-saved-kind="${kind}"]` : "li[data-saved-id]")

const filterChip = (page: Page, label: string): Locator =>
  page.getByRole("group", { name: "Filter saved items" }).getByRole("button", { name: new RegExp(`^${label}`) })

/** New note in Saved, its body typed in. Returns the card. */
async function newNote(page: Page, body: string): Promise<Locator> {
  await railTab(page, "Saved")
  const before = await savedItems(page, "note").count()
  await page.getByRole("button", { name: "New note", exact: true }).click()
  await expect(savedItems(page, "note")).toHaveCount(before + 1)
  const card = savedItems(page, "note").first()
  await card.getByRole("textbox", { name: "Note" }).fill(body)
  return card
}

type Attachment = { kind: string; name?: string; text?: string }
const attachmentsOf = (start: StartRunBody) => (start.forwardedProps?.attachments ?? []) as Attachment[]

/** Wait for the reply to the last message to finish. */
async function settled(page: Page) {
  await expect(page.getByRole("button", { name: "Stop generating" })).toBeHidden()
}

const stored = (page: Page) =>
  page.evaluate(() => JSON.parse(localStorage.getItem("hummingbird-storage") ?? "{}").state ?? {})

test("Use in chat on a note sends its latest text, in this chat only", async ({ page }, info) => {
  const { starts } = await steerRuns(page, {})
  await open(page)

  // The rail: Sources, Saved, Tools, Skills — Notes, Artifacts and Pins are gone.
  for (const gone of ["Notes", "Artifacts", "Pins"]) {
    await expect(page.getByRole("button", { name: gone, exact: true })).toHaveCount(0)
  }
  const card = await newNote(page, "NOTE-V1 the roadmap is A then B")
  await expect(page.getByText(EXPLANATION)).toBeVisible()

  // Use in chat: the note joins this chat's Sources, ticked, "from Saved".
  const use = card.getByRole("button", { name: /^Use .* in chat$/ })
  await use.click()
  await expect(card.getByRole("button", { name: /^Stop using .* in this chat$/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  )
  await page.screenshot({ path: info.outputPath("saved-use-in-chat.png") })
  await railTab(page, "Sources")
  const row = page.locator('li[data-source-lane="saved"]')
  await expect(row).toHaveCount(1)
  await expect(row.locator('[data-source-kind="saved"]')).toHaveText("from Saved")
  await expect(row.locator("[aria-pressed]")).toHaveAttribute("aria-pressed", "true")

  await sendMessage(page, "first turn")
  await expect.poll(() => starts.length).toBe(1)
  expect(attachmentsOf(starts[0])).toEqual([
    expect.objectContaining({
      kind: "inlineFile",
      name: "NOTE-V1 the roadmap is A then B.md",
      text: "NOTE-V1 the roadmap is A then B",
    }),
  ])
  await settled(page)

  // Edit the note: the next turn sends the edited text.
  await railTab(page, "Saved")
  await savedItems(page, "note").first().getByRole("textbox", { name: "Note" }).fill("NOTE-V2 the roadmap is B then A")
  await sendMessage(page, "second turn")
  await expect.poll(() => starts.length).toBe(2)
  expect(attachmentsOf(starts[1]).map((a) => a.text)).toEqual(["NOTE-V2 the roadmap is B then A"])
  await settled(page)

  // Untick it in Sources: the item stays, nothing is sent.
  await railTab(page, "Sources")
  await page.locator('li[data-source-lane="saved"] [aria-pressed]').click()
  await expect(page.locator('li[data-source-lane="saved"] [aria-pressed]')).toHaveAttribute("aria-pressed", "false")
  await sendMessage(page, "third turn")
  await expect.poll(() => starts.length).toBe(3)
  expect(attachmentsOf(starts[2])).toEqual([])
  await settled(page)

  // Another chat doesn't get it.
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
  await expect(page.locator('li[data-source-lane="saved"]')).toHaveCount(0)
  await sendMessage(page, "other chat")
  await expect.poll(() => starts.length).toBe(4)
  expect(attachmentsOf(starts[3])).toEqual([])
  // …and the note is still in Saved.
  await railTab(page, "Saved")
  await expect(savedItems(page, "note")).toHaveCount(1)
})

test("Explain → Pin keeps the answer as an explained note, after a reload too", async ({ page }, info) => {
  await steerRuns(page, {})
  await open(page)
  await sendMessage(page, "photosynthesis basics")
  const answer = assistantBubbles(page).last()
  await expect(answer).toContainText("photosynthesis basics")
  await settled(page)
  const messageId = (await answer.getAttribute("data-selection-scope"))!.slice("message-".length)

  await answer.locator("p").first().selectText()
  await page.getByRole("toolbar", { name: "Selection actions" }).getByRole("button", { name: /Explain/ }).click()
  const popover = page.getByRole("dialog", { name: "Explanation" })
  await expect(popover.getByRole("button", { name: "Copy" })).toBeVisible()
  await popover.getByRole("button", { name: /Pin/ }).click()
  await expect(popover).toBeHidden()

  // The toast's Open shows it in Saved, under Explained.
  const toast = page.locator("[data-sonner-toast]").filter({ hasText: "Explanation saved" })
  await toast.getByRole("button", { name: "Open" }).click()
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(filterChip(page, "Explained")).toHaveAttribute("aria-pressed", "true")
  const card = savedItems(page, "explained")
  await expect(card).toHaveCount(1)
  await expect(card.getByRole("button", { expanded: true })).toBeVisible()

  // Kept as a note of kind "explained", anchored to the message.
  await expect
    .poll(async () => ((await stored(page)).notes ?? []).map((n: { kind?: string }) => n.kind))
    .toEqual(["explained"])
  const [note] = (await stored(page)).notes
  expect(note.messageId).toBe(messageId)
  expect(note.body.startsWith("> ")).toBe(true)

  // The answer saved as an artifact too: both in one list, newest first.
  await answer.hover()
  await page.getByRole("button", { name: "Save as artifact" }).click()
  await filterChip(page, "All").click()
  await expect(savedItems(page)).toHaveCount(2)
  await expect(savedItems(page).first()).toHaveAttribute("data-saved-kind", "artifact")
  await expect(filterChip(page, "All")).toHaveAttribute("aria-pressed", "true")
  await page.waitForTimeout(300) // the chips' colour transition
  await page.screenshot({ path: info.outputPath("saved-desktop.png") })

  await page.reload()
  await composer(page).waitFor()
  await railTab(page, "Saved")
  await expect(savedItems(page)).toHaveCount(2)
  await expect(savedItems(page, "explained")).toHaveCount(1)
  // "from <chat>" jumps to it.
  await expect(savedItems(page, "explained").getByRole("button", { name: /^from / })).toBeVisible()
})

test("This chat narrows Saved to the open chat; filters by kind", async ({ page }) => {
  await open(page)
  await newNote(page, "from the first chat")
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
  await newNote(page, "from the second chat")

  await expect(savedItems(page)).toHaveCount(2)
  const thisChat = page.getByRole("switch", { name: "This chat" })
  await thisChat.click()
  await expect(thisChat).toHaveAttribute("aria-checked", "true")
  await expect(savedItems(page)).toHaveCount(1)
  await expect(savedItems(page).getByRole("textbox", { name: "Note" })).toHaveValue("from the second chat")
  await thisChat.click()
  await expect(savedItems(page)).toHaveCount(2)

  await filterChip(page, "Code & docs").click()
  await expect(savedItems(page)).toHaveCount(0)
  await filterChip(page, "Notes").click()
  await expect(savedItems(page)).toHaveCount(2)
})

test("an old browser on the Pins tab opens Saved after the upgrade (D4)", async ({ page }) => {
  await page.addInitScript(
    ({ version }) => {
      if (localStorage.getItem("e2e-seeded")) return
      localStorage.setItem(
        "hummingbird-storage",
        JSON.stringify({ state: { resourcesSidebarOpen: true, resourcesSidebarTab: "pins" }, version }),
      )
      localStorage.setItem("e2e-seeded", "1")
    },
    { version: BEFORE_SAVED },
  )
  await open(page)
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText(EXPLANATION)).toBeVisible()
  for (const gone of ["Notes", "Artifacts", "Pins"]) {
    await expect(page.getByRole("button", { name: gone, exact: true })).toHaveCount(0)
  }
})

test("phone: the drawer shows Saved and fits the screen", async ({ page }, info) => {
  await open(page)
  await newNote(page, "a note on a phone")
  await page.setViewportSize(PHONE)
  await page.getByRole("button", { name: "Open resources panel" }).first().click()
  const drawer = page.getByRole("dialog", { name: "Resources" })
  await expect(drawer).toBeVisible()
  await expect
    .poll(async () => {
      const box = await drawer.boundingBox()
      return box ? box.x + box.width : Number.POSITIVE_INFINITY
    })
    .toBeLessThanOrEqual(PHONE.width + 1)
  const tab = drawer.getByRole("button", { name: "Saved", exact: true })
  await expect(tab).toHaveAttribute("aria-pressed", "true")
  await expect(drawer.getByText(EXPLANATION)).toBeVisible()
  for (const name of ["Sources", "Saved", "Tools", "Skills", "New note", "Use a phone note in chat"]) {
    const control = name.startsWith("Use ")
      ? drawer.getByRole("button", { name: /^Use .* in chat$/ })
      : drawer.getByRole("button", { name, exact: true })
    const box = (await control.boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width + 1)
  }
  const horizontal = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(horizontal).toBeLessThanOrEqual(0)
  await page.screenshot({ path: info.outputPath("saved-phone.png") })
})
