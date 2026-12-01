import { expect, test } from "@playwright/test"

import { openChat } from "./support/runs"

/**
 * Signed out (the smoke's Supabase is a fake with no session), the
 * browser-side settings — theme, colour scheme, the editor and citation
 * toggles, the local cache, custom instructions — are reachable from the
 * sidebar footer. The account-bound ones (cloud sync, memory, sign out)
 * stay signed-in only.
 */

test("signed out: the footer's Settings opens the browser-side settings", async ({ page }) => {
  await openChat(page)
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible()

  await page.getByRole("button", { name: "Settings", exact: true }).click()
  const menu = page.getByRole("dialog")
  await expect(menu.getByText("Theme")).toBeVisible()
  await expect(menu.getByText("Color scheme")).toBeVisible()
  await expect(menu.getByRole("switch", { name: /inline autocomplete/i })).toBeVisible()
  await expect(menu.getByRole("switch", { name: /citation verification/i })).toBeVisible()
  await expect(menu.getByText("Local file cache")).toBeVisible()

  // Account-bound settings aren't offered to a signed-out user.
  await expect(menu.getByText("Cloud sync")).toHaveCount(0)
  await expect(menu.getByText("Enable memory")).toHaveCount(0)
  await expect(menu.getByRole("button", { name: "Sign out" })).toHaveCount(0)

  // A setting takes effect: the theme drives the `.dark` class on <html>.
  await menu.getByRole("button", { name: "Light" }).click()
  await expect(page.locator("html")).not.toHaveClass(/(^|\s)dark(\s|$)/)
  await menu.getByRole("button", { name: "Dark" }).click()
  await expect(page.locator("html")).toHaveClass(/(^|\s)dark(\s|$)/)

  // Custom instructions open from the menu.
  await menu.getByRole("button", { name: "Custom instructions" }).click()
  await expect(page.getByRole("dialog", { name: "Custom instructions" })).toBeVisible()
})
