import { expect, test, type Page } from "@playwright/test"

import { AGENT_PY_ORIGIN } from "./support/env"
import { ERROR_TITLE, assistantBubbles, openChat, sendMessage, steerRuns } from "./support/runs"

/**
 * The Agent menu (harness trials wave 3, H2): which agent runs a chat's
 * turns. The suite's agent-py offers the test agent `stub-alt` on every
 * model (`RUNS_STUB_HARNESS=true` + `RUNS_AGENTS=native,stub-alt`,
 * `playwright.config.ts`), a second stub that answers `Stub-alt reply to:
 * <text>` where the native stub answers `Stub reply to: <text>`.
 */

const agentMenu = (page: Page) => page.getByRole("combobox", { name: "Agent", exact: true })

async function pickAgent(page: Page, label: string): Promise<void> {
  await agentMenu(page).click()
  await page.getByRole("option", { name: label, exact: true }).click()
  await expect(agentMenu(page)).toHaveText(label)
}

test("a model with a second agent: the menu runs the chat on it, sent as forwardedProps.agent", async ({ page }) => {
  const { starts } = await steerRuns(page, { steps: 1 })
  await openChat(page)

  await expect(agentMenu(page)).toHaveText("Native")
  await pickAgent(page, "stub-alt")

  await sendMessage(page, "alt smoke")
  await expect(assistantBubbles(page).last()).toContainText("Stub-alt reply to: alt smoke")
  await expect(page.getByText(ERROR_TITLE)).toHaveCount(0)
  expect(starts).toHaveLength(1)
  expect(starts[0].forwardedProps?.agent).toBe("stub-alt")

  // Back to Native: nothing is sent (absent means native).
  await pickAgent(page, "Native")
  await sendMessage(page, "native smoke")
  await expect(assistantBubbles(page).last()).toContainText("Stub reply to: native smoke")
  expect(starts).toHaveLength(2)
  expect(starts[1].forwardedProps?.agent).toBeUndefined()
})

test("the choice is saved per chat", async ({ page }) => {
  await steerRuns(page, { steps: 1 })
  await openChat(page)
  await pickAgent(page, "stub-alt")

  // A new chat starts on Native…
  await page.getByRole("button", { name: "New chat", exact: true }).click()
  await expect(agentMenu(page)).toHaveText("Native")

  // …while the first keeps its agent, persisted with the chat (v38).
  const storedAgents = () =>
    page.evaluate(() => {
      const raw = localStorage.getItem("hummingbird-storage")
      const state = raw
        ? (JSON.parse(raw) as { state: { conversations: { runAgent?: string }[] } }).state
        : null
      return (state?.conversations ?? []).map((c) => c.runAgent ?? "native")
    })
  await expect.poll(storedAgents).toContain("stub-alt")
  await page.reload()
  await expect(agentMenu(page)).toHaveText("Native") // the active (new) chat
  expect(await storedAgents()).toContain("stub-alt")
})

test("a model offering only Native shows no Agent menu", async ({ page }) => {
  await page.route(`${AGENT_PY_ORIGIN}/v1/models`, async (route) => {
    const res = await route.fetch()
    const body = (await res.json()) as { models: { agents?: string[] }[] }
    for (const m of body.models) m.agents = ["native"]
    await route.fulfill({ response: res, json: body })
  })
  await openChat(page)
  await expect(page.getByRole("combobox", { name: "Model", exact: true })).toBeVisible()
  await expect(agentMenu(page)).toHaveCount(0)
})

test("an agent-py from before H38 lists the native agent as `standard`: the menu shows it once, as Native", async ({ page }) => {
  const { starts } = await steerRuns(page, { steps: 1 })
  await page.route(`${AGENT_PY_ORIGIN}/v1/models`, async (route) => {
    const res = await route.fetch()
    const body = (await res.json()) as { models: { agents?: string[] }[] }
    for (const m of body.models) m.agents = ["standard", "stub-alt"]
    await route.fulfill({ response: res, json: body })
  })
  await openChat(page)
  await expect(agentMenu(page)).toHaveText("Native")
  await agentMenu(page).click()
  await expect(page.getByRole("option")).toHaveText(["Native", "stub-alt"])
  await page.keyboard.press("Escape")

  await sendMessage(page, "former id smoke")
  await expect(assistantBubbles(page).last()).toContainText("Stub reply to: former id smoke")
  expect(starts.at(-1)?.forwardedProps?.agent).toBeUndefined()
})

test("a chat whose agent its model no longer offers runs Native, with a note, and gets it back (H27)", async ({ page }) => {
  const { starts } = await steerRuns(page, { steps: 1 })
  await openChat(page)
  await pickAgent(page, "stub-alt")

  // The deploy stops offering it (e.g. RUNS_AGENTS changed): reload with a
  // list where every model runs Native only.
  await page.route(`${AGENT_PY_ORIGIN}/v1/models`, async (route) => {
    const res = await route.fetch()
    const body = (await res.json()) as { models: { agents?: string[] }[] }
    for (const m of body.models) m.agents = ["native"]
    await route.fulfill({ response: res, json: body })
  })
  await page.reload()
  await expect(page.getByText("stub-alt isn't available for this model here. Running Native for now.")).toBeVisible()
  await expect(agentMenu(page)).toHaveCount(0)

  await sendMessage(page, "fallback smoke")
  await expect(assistantBubbles(page).last()).toContainText("Stub reply to: fallback smoke")
  expect(starts.at(-1)?.forwardedProps?.agent).toBeUndefined()

  // The deploy offers it again: the chat's own choice was kept, not overwritten.
  await page.unroute(`${AGENT_PY_ORIGIN}/v1/models`)
  await page.reload()
  await expect(agentMenu(page)).toHaveText("stub-alt")
  await sendMessage(page, "restored smoke")
  await expect(assistantBubbles(page).last()).toContainText("Stub-alt reply to: restored smoke")
  expect(starts.at(-1)?.forwardedProps?.agent).toBe("stub-alt")
})
