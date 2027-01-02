import { expect, test } from "@playwright/test"

test.beforeEach(async ({ request }) => {
  await request.post("/api/sample/reset")
})

test("an attack leads to who did it, and Back to the list", async ({ page }) => {
  await page.goto("/security")
  await expect(page.locator("[data-slot=chart] svg .recharts-bar-rectangle").first()).toBeVisible()
  await page.getByRole("region", { name: "What they tried" }).getByRole("link", { name: "Guessing passwords" }).click()
  await expect(page).toHaveURL("/security?show=attacks&tried=Guessing+passwords")
  await page.getByRole("table", { name: "Attacks" }).getByRole("link", { name: "198.51.100.213" }).first().click()
  const window_ = page.getByRole("dialog", { name: "198.51.100.213" })
  await expect(window_.getByText("POST /login 401").first()).toBeVisible()
  await page.goBack()
  await expect(window_).toBeHidden()
  await expect(page).toHaveURL("/security?show=attacks&tried=Guessing+passwords")
})

test("a platform admin stops watching, and Security says so", async ({ page }) => {
  await page.goto("/admin/security")
  await page.getByRole("switch", { name: "Watch for attacks" }).click()
  await page.getByRole("button", { name: "Stop watching" }).click()
  await expect(page.getByRole("switch", { name: "Watch for attacks" })).not.toBeChecked()
  await page.goto("/security")
  await expect(page.getByRole("link", { name: "Start watching" })).toBeVisible()
})
