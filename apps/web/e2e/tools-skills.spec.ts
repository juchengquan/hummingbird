import { expect, test, type Locator, type Page } from "@playwright/test"

import { STORE_VERSION } from "../lib/client/hooks/store/migrate"

import { composer, sendMessage, steerRuns, stopButton, type StartRunBody } from "./support/runs"
import { PHONE } from "./support/tasks-fake"

/**
 * The right rail's Tools and Skills tabs (docs/PLAN-right-rail.md, wave
 * 3). Tools: the built-in tools and the workspace's MCP servers — the
 * server switch is the one workspace settings has. Skills: the user
 * skills (SKILL.md) whose instructions join the system prompt. Driven
 * through the tabs, down to the `forwardedProps` a turn sends.
 */

const TOOLS_EXPLANATION = "What the AI can do in this chat."
const SKILLS_EXPLANATION = "Standing instructions the AI follows in this workspace."

/** A local-mode MCP server with one discovered tool and a saved credential. */
const SERVER = {
  id: "33333333-3333-4333-8333-333333333333",
  workspaceId: "default",
  name: "Notes MCP",
  url: "https://mcp.example.com/mcp",
  transport: "http",
  credentialMode: "local",
  enabled: true,
  capabilities: { tools: [{ name: "search", description: "Search notes", inputSchema: { type: "object" } }] },
  createdAt: "2026-01-01T00:00:00.000Z",
  updatedAt: "2026-01-01T00:00:00.000Z",
}

/** A user skill, on, whose instructions carry a marker. */
const SKILL = {
  id: "44444444-4444-4444-8444-444444444444",
  workspaceId: "default",
  name: "Brief replies",
  description: "Keeps answers short",
  whenToUse: "",
  body: "SKILL-MARKER: answer in one sentence.",
  enabled: true,
  createdAt: "2026-01-01T00:00:00.000Z",
  updatedAt: "2026-01-01T00:00:00.000Z",
}

async function open(page: Page, state: Record<string, unknown> = {}) {
  await page.addInitScript(
    ({ state, version, creds }) => {
      if (localStorage.getItem("e2e-seeded")) return
      localStorage.setItem("hummingbird-storage", JSON.stringify({ state, version }))
      localStorage.setItem("hummingbird-mcp-creds-v1", JSON.stringify(creds))
      localStorage.setItem("e2e-seeded", "1")
    },
    {
      state: { mcpServers: [SERVER], userSkills: [SKILL], resourcesSidebarOpen: true, ...state },
      version: STORE_VERSION,
      creds: { [SERVER.id]: { type: "bearer", headers: { Authorization: "Bearer e2e" } } },
    },
  )
  await page.goto("/")
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
}

/** The desktop rail's tab button. */
const railTab = (page: Page, name: string): Locator =>
  page.locator("aside").getByRole("button", { name, exact: true })

async function showTab(page: Page, name: "Tools" | "Skills") {
  const tab = railTab(page, name)
  if ((await tab.getAttribute("aria-pressed")) !== "true") await tab.click()
  await expect(tab).toHaveAttribute("aria-pressed", "true")
}

/** The MCP server's row in the Tools tab. */
const serverRow = (page: Page): Locator => page.locator(`li[data-mcp-server="${SERVER.id}"]`)

type LocalServer = { id: string }
const localServersOf = (start: StartRunBody) =>
  start.forwardedProps?.localMcpServers as LocalServer[] | undefined
const skillIdsOf = (start: StartRunBody) =>
  ((start.forwardedProps?.skills ?? []) as { id: string }[]).map((s) => s.id)
const systemPromptOf = (start: StartRunBody) => (start.forwardedProps?.systemPrompt as string | undefined) ?? ""

async function send(page: Page, starts: StartRunBody[], text: string): Promise<StartRunBody> {
  await expect(stopButton(page)).toBeHidden()
  const before = starts.length
  await sendMessage(page, text)
  await expect.poll(() => starts.length).toBe(before + 1)
  return starts[before]
}

test("Tools: the MCP switch is the one in workspace settings; an off server's tools aren't offered", async ({ page }, info) => {
  const { starts } = await steerRuns(page, {})
  await open(page)
  await showTab(page, "Tools")
  await expect(page.getByText(TOOLS_EXPLANATION)).toBeVisible()

  const row = serverRow(page)
  await expect(row).toContainText("Notes MCP")
  await expect(row).toContainText("1 tool")
  const toolsSwitch = row.getByRole("switch")
  await expect(toolsSwitch).toBeChecked()
  await page.screenshot({ path: info.outputPath("tools-desktop.png"), fullPage: false, animations: "disabled" })

  // On: the server and its tools go with the turn.
  expect(localServersOf(await send(page, starts, "with mcp"))).toMatchObject([{ id: SERVER.id }])

  // Off in Tools → off in workspace settings (opened at its MCP section).
  await toolsSwitch.click()
  await expect(toolsSwitch).not.toBeChecked()
  await page.getByRole("button", { name: "Manage connections…" }).click()
  const settings = page.getByRole("dialog", { name: "Workspace settings" })
  await expect(settings).toBeVisible()
  const settingsSwitch = settings.getByRole("switch", { name: /Notes MCP$/ })
  await expect(settingsSwitch).toBeInViewport()
  await expect(settingsSwitch).not.toBeChecked()
  await page.keyboard.press("Escape")
  await expect(settings).toBeHidden()

  // Off: the next turn doesn't offer it.
  expect(localServersOf(await send(page, starts, "without mcp"))).toBeUndefined()

  // On in settings → on in Tools, and offered again.
  await page.getByRole("button", { name: "Manage connections…" }).click()
  await settings.getByRole("switch", { name: /Notes MCP$/ }).click()
  await expect(settings.getByRole("switch", { name: /Notes MCP$/ })).toBeChecked()
  await page.keyboard.press("Escape")
  await expect(settings).toBeHidden()
  await expect(toolsSwitch).toBeChecked()
  expect(localServersOf(await send(page, starts, "with mcp again"))).toMatchObject([{ id: SERVER.id }])
})

test("Tools: no MCP servers — a short line and Manage connections…", async ({ page }) => {
  await open(page, { mcpServers: [] })
  await showTab(page, "Tools")
  await expect(page.getByText("No MCP servers connected.", { exact: false })).toBeVisible()
  await page.getByRole("button", { name: "Manage connections…" }).click()
  await expect(page.getByRole("dialog", { name: "Workspace settings" }).getByText("MCP servers", { exact: true })).toBeInViewport()
})

test("Tools: a built-in tool switched off isn't enabled on the next turn", async ({ page }) => {
  const { starts } = await steerRuns(page, {})
  await open(page)
  await showTab(page, "Tools")

  const webFetch = page.getByRole("switch", { name: /^(Enable|Disable) Web fetch$/ })
  await expect(webFetch).not.toBeChecked()
  await webFetch.click()
  await expect(webFetch).toBeChecked()
  expect(skillIdsOf(await send(page, starts, "fetch on"))).toContain("webFetch")

  await webFetch.click()
  await expect(webFetch).not.toBeChecked()
  expect(skillIdsOf(await send(page, starts, "fetch off"))).not.toContain("webFetch")
})

test("Skills: a skill switched off leaves the system prompt; New skill… adds one", async ({ page }, info) => {
  const { starts } = await steerRuns(page, {})
  await open(page)
  await showTab(page, "Skills")
  await expect(page.getByText(SKILLS_EXPLANATION)).toBeVisible()

  const row = page.locator(`li[data-skill="${SKILL.id}"]`)
  await expect(row).toContainText("Brief replies")
  const toggle = row.getByRole("switch")
  await expect(toggle).toBeChecked()
  await page.screenshot({ path: info.outputPath("skills-desktop.png"), fullPage: false, animations: "disabled" })

  expect(systemPromptOf(await send(page, starts, "skill on"))).toContain("SKILL-MARKER")

  await toggle.click()
  await expect(toggle).not.toBeChecked()
  expect(systemPromptOf(await send(page, starts, "skill off"))).not.toContain("SKILL-MARKER")

  // New skill…: the dialog opens on its form and closes on Create; the new
  // skill is on, and its instructions go with the next turn.
  await page.getByRole("button", { name: "New skill…" }).click()
  const dialog = page.getByRole("dialog", { name: "New skill" })
  await dialog.getByPlaceholder("Code reviewer", { exact: true }).fill("Cite sources")
  await dialog.getByPlaceholder(/You are a meticulous code reviewer/).fill("NEW-SKILL-MARKER: cite everything.")
  await dialog.getByRole("button", { name: "Create", exact: true }).click()
  await expect(dialog).toBeHidden()
  const created = page.locator("li[data-skill]").filter({ hasText: "Cite sources" })
  await expect(created.getByRole("switch")).toBeChecked()
  const prompt = systemPromptOf(await send(page, starts, "new skill"))
  expect(prompt).toContain("NEW-SKILL-MARKER")
  expect(prompt).not.toContain("SKILL-MARKER: answer")

  // A skill's name opens it for editing.
  await created.getByRole("button", { name: /Cite sources/ }).click()
  await expect(page.getByRole("dialog", { name: "Edit skill" })).toBeVisible()
  await expect(page.getByRole("dialog").getByPlaceholder("Code reviewer", { exact: true })).toHaveValue("Cite sources")

  // /skills keeps working.
  await page.keyboard.press("Escape")
  await composer(page).fill("/skills ")
  await composer(page).press("Enter")
  await expect(page.getByRole("dialog", { name: "Skills" })).toBeVisible()
})

test("a saved Skills tab (the old tool switches) opens on Tools after the upgrade (D4)", async ({ page }) => {
  // A browser from before the Tools step (store v39), its rail left on the
  // old Skills tab.
  await page.addInitScript(
    ({ version }) => {
      if (localStorage.getItem("e2e-seeded")) return
      localStorage.setItem(
        "hummingbird-storage",
        JSON.stringify({ state: { resourcesSidebarOpen: true, resourcesSidebarTab: "skills" }, version }),
      )
      localStorage.setItem("e2e-seeded", "1")
    },
    { version: 39 },
  )
  await page.goto("/")
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await composer(page).waitFor()
  await expect(railTab(page, "Tools")).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText(TOOLS_EXPLANATION)).toBeVisible()
  await expect(page.getByRole("switch", { name: /Web fetch$/ })).toBeVisible()
})

test("phone: the drawer shows Tools and Skills and fits the screen", async ({ page }, info) => {
  await open(page)
  // A project workspace: the drawer's widest strip (Tasks + six tabs).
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
  await expect
    .poll(async () => {
      const box = await drawer.boundingBox()
      return box ? box.x + box.width : Number.POSITIVE_INFINITY
    })
    .toBeLessThanOrEqual(PHONE.width + 1)

  for (const name of ["Tasks", "Sources", "Notes", "Artifacts", "Pins", "Tools", "Skills"]) {
    const box = (await drawer.getByRole("button", { name, exact: true }).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width + 1)
  }

  await drawer.getByRole("button", { name: "Tools", exact: true }).click()
  await expect(drawer.getByText(TOOLS_EXPLANATION)).toBeVisible()
  await expect(drawer.getByRole("button", { name: "Manage connections…" })).toBeVisible()
  await page.screenshot({ path: info.outputPath("tools-phone.png"), fullPage: false, animations: "disabled" })

  await drawer.getByRole("button", { name: "Skills", exact: true }).click()
  await expect(drawer.getByText(SKILLS_EXPLANATION)).toBeVisible()
  const newSkill = (await drawer.getByRole("button", { name: "New skill…" }).boundingBox())!
  expect(newSkill.x + newSkill.width).toBeLessThanOrEqual(PHONE.width + 1)

  const horizontal = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(horizontal).toBeLessThanOrEqual(0)
  const strip = await drawer.evaluate((el) => {
    const s = el.querySelector("div.overflow-x-auto") as HTMLElement | null
    return s ? s.scrollWidth - s.clientWidth : 0
  })
  expect(strip).toBeLessThanOrEqual(0)
  await page.screenshot({ path: info.outputPath("skills-phone.png"), fullPage: false, animations: "disabled" })
})
