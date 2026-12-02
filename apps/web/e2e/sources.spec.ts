import { expect, test, type Locator, type Page } from "@playwright/test"

import { STORE_VERSION } from "../lib/client/hooks/store/migrate"

import { AGENT_PY_ORIGIN } from "./support/env"
import { composer, sendMessage, steerRuns, type StartRunBody } from "./support/runs"
import { PHONE } from "./support/tasks-fake"

/**
 * The right rail's Sources tab (docs/PLAN-right-rail.md, wave 1): files,
 * web pages and MCP resources in one tab whose one job is choosing what
 * the AI reads in this chat. Driven through the tab's own add actions,
 * down to the `forwardedProps.attachments` a turn sends.
 */

const EXPLANATION = "Ticked items are read by the AI in this chat."

/** A local-mode MCP server whose discovery found one resource. */
const SERVER = {
  id: "22222222-2222-4222-8222-222222222222",
  workspaceId: "default",
  name: "Notes MCP",
  url: "https://mcp.example.com/mcp",
  transport: "http",
  credentialMode: "local",
  enabled: true,
  capabilities: {
    tools: [],
    resources: [{ uri: "notes://roadmap", name: "Roadmap", mimeType: "text/markdown" }],
  },
  createdAt: "2026-01-01T00:00:00.000Z",
  updatedAt: "2026-01-01T00:00:00.000Z",
}

const PAGE = {
  url: "https://example.com/tea",
  title: "Tea history",
  content: "PAGE-MARKER tea came from China.",
  contentTruncated: false,
  contentHash: "e2e-hash",
}

async function open(page: Page, state: Record<string, unknown> = {}) {
  await page.addInitScript(
    ({ state, version }) => {
      if (localStorage.getItem("e2e-seeded")) return
      localStorage.setItem("hummingbird-storage", JSON.stringify({ state, version }))
      localStorage.setItem("e2e-seeded", "1")
    },
    { state: { mcpServers: [SERVER], ...state }, version: STORE_VERSION },
  )
  await page.goto("/")
  await page.getByRole("button", { name: "New chat" }).click()
  await composer(page).waitFor()
}

/** A source row by its name: a toggle (`aria-pressed`) for a workspace item. */
const sourceRow = (page: Page, name: string | RegExp): Locator =>
  page.locator("li[data-source-lane]").filter({ hasText: name })

type StoredFile = { name: string; extractionStatus?: string }
const storedFile = (page: Page, name: string) =>
  page.evaluate((name) => {
    const s = JSON.parse(localStorage.getItem("hummingbird-storage") ?? "{}")
    return ((s.state?.files ?? []) as StoredFile[]).find((f) => f.name === name) ?? null
  }, name)

async function upload(page: Page, button: Locator, name: string, text: string) {
  const chooser = page.waitForEvent("filechooser")
  await button.click()
  await (await chooser).setFiles({ name, mimeType: "text/plain", buffer: Buffer.from(text) })
  await expect.poll(async () => (await storedFile(page, name))?.extractionStatus).toBe("done")
}

type Attachment = { kind: string; name?: string; text?: string; id?: string; uri?: string; title?: string }
const attachmentsOf = (start: StartRunBody) =>
  ((start.forwardedProps?.attachments ?? []) as Attachment[])

test("Sources: a ticked file, web page and MCP resource each go with the turn; unticked ones don't", async ({ page }, info) => {
  const { starts } = await steerRuns(page, {})
  await page.route(`${AGENT_PY_ORIGIN}/v1/url/fetch`, (route) =>
    route.fulfill({ json: { ok: true, bookmark: PAGE } }),
  )
  await open(page)

  // The rail opens on Sources (the new default) with its one-line job.
  await expect(page.getByRole("button", { name: "Sources", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText(EXPLANATION)).toBeVisible()

  // Upload file: into the workspace, ticked for this chat.
  await upload(page, page.getByRole("button", { name: "Upload file", exact: true }), "brief.txt", "FILE-MARKER brief\n")
  const file = sourceRow(page, "brief.txt")
  await expect(file.locator("[aria-pressed]")).toHaveAttribute("aria-pressed", "true")
  await expect(file.locator('[data-source-kind="file"]')).toHaveText("file")

  // Add web page: fetched by agent-py, saved, ticked.
  await page.getByRole("button", { name: "Add web page", exact: true }).click()
  const dialog = page.getByRole("dialog", { name: "Add a web page" })
  await dialog.getByPlaceholder("https://example.com/article").fill(PAGE.url)
  await dialog.getByRole("button", { name: "Add web page" }).click()
  await expect(dialog).toBeHidden()
  const webPage = sourceRow(page, "Tea history")
  await expect(webPage.locator("[aria-pressed]")).toHaveAttribute("aria-pressed", "true")
  await expect(webPage.locator('[data-source-kind="webPage"]')).toHaveText("web page")

  // Add from MCP…: picked from the server's resources, then ticked.
  await page.getByRole("button", { name: "Add from MCP…", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: /Roadmap/ }).click()
  const resource = sourceRow(page, "Roadmap")
  await expect(resource.locator('[data-source-kind="mcpResource"]')).toHaveText("MCP resource")
  const resourceToggle = resource.locator("[aria-pressed]")
  await expect(resourceToggle).toHaveAttribute("aria-pressed", "false")
  await resourceToggle.click()
  await expect(resourceToggle).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText("3 of 3 ticked")).toBeVisible()
  await page.screenshot({ path: info.outputPath("sources-desktop.png"), fullPage: false })

  await sendMessage(page, "sources smoke")
  await expect.poll(() => starts.length).toBe(1)
  const first = attachmentsOf(starts[0])
  expect(first).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ kind: "inlineFile", name: "brief.txt", text: expect.stringContaining("FILE-MARKER") }),
      expect.objectContaining({ kind: "bookmark", url: PAGE.url, text: PAGE.content }),
      expect.objectContaining({ kind: "mcpResource", serverId: SERVER.id, uri: "notes://roadmap" }),
    ]),
  )
  expect(first).toHaveLength(3)

  // Untick the file and the web page: only the MCP resource goes next turn.
  await file.locator("[aria-pressed]").click()
  await webPage.locator("[aria-pressed]").click()
  await expect(page.getByText("1 of 3 ticked")).toBeVisible()
  await expect(page.getByRole("button", { name: "Stop generating" })).toBeHidden()
  await sendMessage(page, "sources smoke again")
  await expect.poll(() => starts.length).toBe(2)
  expect(attachmentsOf(starts[1]).map((a) => a.kind)).toEqual(["mcpResource"])
})

test("Sources: a file attached in the composer belongs to this chat — labelled, always read", async ({ page }) => {
  const { starts } = await steerRuns(page, {})
  await open(page)

  await page.getByRole("button", { name: "Attach context" }).click()
  const picker = page.getByRole("dialog")
  await upload(page, picker.getByRole("button", { name: "Upload file", exact: true }), "private.txt", "PRIVATE-MARKER\n")
  await page.keyboard.press("Escape")

  const row = sourceRow(page, "private.txt")
  await expect(row).toHaveAttribute("data-source-lane", "chat")
  await expect(row.getByText("this chat", { exact: true })).toBeVisible()
  await expect(row.locator('[data-source-kind="file"]')).toHaveText("file")
  // Nothing to untick: it's read until it's removed from the chat.
  await expect(row.locator("[aria-pressed]")).toHaveCount(0)

  await sendMessage(page, "private smoke")
  await expect.poll(() => starts.length).toBe(1)
  expect(attachmentsOf(starts[0])).toEqual([
    expect.objectContaining({ kind: "inlineFile", name: "private.txt", text: expect.stringContaining("PRIVATE-MARKER") }),
  ])
})

test("a saved Links tab opens on Sources after the upgrade (D4)", async ({ page }) => {
  // A browser from before the v39 step (store v38), its rail left on Links.
  await page.addInitScript(
    ({ version }) => {
      if (localStorage.getItem("e2e-seeded")) return
      localStorage.setItem(
        "hummingbird-storage",
        JSON.stringify({ state: { resourcesSidebarOpen: true, resourcesSidebarTab: "links" }, version }),
      )
      localStorage.setItem("e2e-seeded", "1")
    },
    { version: 38 },
  )
  await page.goto("/")
  await page.getByRole("button", { name: "New chat" }).click()
  await composer(page).waitFor()
  await expect(page.getByRole("button", { name: "Sources", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText(EXPLANATION)).toBeVisible()
  for (const gone of ["Files", "Links", "MCP", "Notes", "Artifacts", "Pins"]) {
    await expect(page.getByRole("button", { name: gone, exact: true })).toHaveCount(0)
  }
})

test("phone: the drawer shows Sources and fits the screen", async ({ page }, info) => {
  await open(page)
  // A project workspace: the drawer's widest strip (Tasks + three tabs).
  await page.waitForTimeout(300) // the store's debounced write
  await page.evaluate(() => {
    const saved = JSON.parse(localStorage.getItem("hummingbird-storage")!)
    const workspace = saved.state.workspaces.find((w: { id: string }) => w.id === saved.state.activeWorkspaceId)
    workspace.isProject = true
    localStorage.setItem("hummingbird-storage", JSON.stringify(saved))
  })
  await page.reload()
  await composer(page).waitFor()
  await page.setViewportSize(PHONE)
  await page.getByRole("button", { name: "Open resources panel" }).first().click()
  const drawer = page.getByRole("dialog", { name: "Resources" })
  await expect(drawer).toBeVisible()
  // The sheet slides in from the right edge: measure once it has landed.
  await expect
    .poll(async () => {
      const box = await drawer.boundingBox()
      return box ? box.x + box.width : Number.POSITIVE_INFINITY
    })
    .toBeLessThanOrEqual(PHONE.width + 1)
  const tab = drawer.getByRole("button", { name: "Sources", exact: true })
  await expect(tab).toHaveAttribute("aria-pressed", "true")
  await expect(drawer.getByText(EXPLANATION)).toBeVisible()
  for (const name of ["Tasks", "Sources", "Saved", "Tools", "Skills"]) {
    const box = (await drawer.getByRole("button", { name, exact: true }).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width + 1)
  }
  for (const name of ["Upload file", "Add web page", "Add from MCP…"]) {
    const box = (await drawer.getByRole("button", { name, exact: true }).boundingBox())!
    expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width + 1)
  }
  const horizontal = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(horizontal).toBeLessThanOrEqual(0)
  await page.screenshot({ path: info.outputPath("sources-phone.png"), fullPage: false })
})
