import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

/** It fits, and people who can't see it can use it. */
async function expectGood(page: Page) {
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
  const { violations } = await new AxeBuilder({ page }).analyze()
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious.map((v) => [v.id, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
}

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    test.use({ viewport: { width, height: 800 }, contextOptions: { reducedMotion: "reduce" } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("backs up, plans and restores an app", async ({ page }) => {
      await page.goto("/projects/harbor-cafe/settings/backups")
      await page.getByLabel("Keep on this server").fill(kind === "a desk" ? "5" : "4")
      await page.getByRole("button", { name: "Save changes" }).click()
      await expect(page.getByText("Changes saved")).toBeVisible()
      await expectGood(page)
      await page.screenshot({ path: `test-results/plan-${width}.png`, fullPage: true })
      await page.getByRole("table", { name: "Apps and their backups" }).getByRole("link", { name: "web" }).click()

      const all = page.getByRole("region", { name: "All backups" })
      await expect(page.getByRole("table", { name: "What is backed up" })).toBeVisible()
      await expectGood(page)
      const before = await all.getByRole("listitem").count()
      await page.getByRole("button", { name: "Back up now" }).click()
      await expect(all.getByRole("listitem")).toHaveCount(Math.min(before + 2, 10))

      await all.getByRole("button", { name: /^Restore app files/ }).first().click()
      const question = page.getByRole("alertdialog")
      await expect(question.getByRole("button", { name: "Restore" })).toBeDisabled()
      await expectGood(page)
      await question.getByLabel("Type web to confirm").fill("web")
      await question.getByRole("button", { name: "Restore" }).click()
      await expect(all.getByText(/^Restored on/).first()).toBeVisible()
      await page.screenshot({ path: `test-results/backups-${width}.png`, fullPage: true })
    })

    test("shows a platform admin the storage, the panel and every team", async ({ page }) => {
      await page.goto("/admin/backups")
      await expect(page.getByText("Protected for 30 days")).toBeVisible()
      await expect(page.getByRole("table", { name: "Teams' backups" }).getByText("1 failed")).toBeVisible()
      await page.getByRole("button", { name: "Change the key" }).click()
      await expect(page.getByLabel("Application key")).toBeVisible()
      await expectGood(page)
      await page.screenshot({ path: `test-results/admin-backups-${width}.png`, fullPage: true })
    })
  })
}
