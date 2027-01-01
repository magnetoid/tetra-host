import { expect, test } from "@playwright/test"

test.beforeEach(async ({ request }) => {
  await request.post("/api/sample/reset")
})

test("Analytics is narrowed down to a country and back", async ({ page }) => {
  await page.goto("/analytics")
  await expect(page.locator("[data-slot=chart] svg path.recharts-area-area")).toBeVisible()
  await page.getByRole("link", { name: "30 days" }).click()
  await expect(page).toHaveURL("/analytics?period=30d")

  await page.getByRole("navigation", { name: "Details" }).getByRole("link", { name: "Countries" }).click()
  await page.getByRole("list", { name: "Countries" }).getByRole("link", { name: "Serbia" }).click()
  await expect(page).toHaveURL("/analytics?period=30d&country=RS&show=countries")
  await expect(page.getByText("Country: Serbia")).toBeVisible()
  await expect(page.getByRole("list", { name: "Countries" }).getByRole("listitem")).toHaveCount(1)

  await page.getByRole("link", { name: "Show all again, not only Serbia" }).click()
  await expect(page).toHaveURL("/analytics?period=30d&show=countries")
  await expect(page.getByRole("list", { name: "Countries" }).getByRole("listitem")).toHaveCount(6)
})

test("the chart says what a day had, and its numbers are saved as a file", async ({ page }) => {
  await page.goto("/analytics")
  const chart = page.locator("[data-slot=chart]")
  await expect(chart.locator("path.recharts-area-area")).toBeVisible()
  await chart.hover()
  await expect(chart.locator(".recharts-tooltip-wrapper")).toContainText("Visits")
  const file = page.waitForEvent("download")
  await page.getByRole("button", { name: "Download as CSV" }).click()
  expect((await file).suggestedFilename()).toBe("analytics.csv")
})
