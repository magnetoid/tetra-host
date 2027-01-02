import type { Page } from "@playwright/test"

import { expectGood } from "./good"
import { expect, test } from "./start"

const rows = (page: Page) => page.locator("ul.rows-arrive > li")
const all = (page: Page) => page.getByRole("list", { name: "All projects" })

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a tablet", 834, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    test.use({ viewport: { width, height: 900 } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("shows what all projects have, and sorts them by it", async ({ page }) => {
      await page.goto("/projects")
      await expect(all(page).getByRole("link")).toHaveText(["Visitors", "Requests", "Memory", "Disk"])
      const phone = width < 821
      const said = /[\d,]+ visitors?, [\d.]+ [MG]B of memory$/
      const harbor = rows(page).filter({ hasText: "Harbor Cafe" })
      await expect(harbor.getByText(said)).toBeVisible({ visible: phone })
      await expect(harbor.getByRole("img", { name: /^Visits per day/ })).toBeVisible({ visible: !phone })
      await expectGood(page)

      await page.getByLabel("Sort by").selectOption("Memory")
      await expect(page).toHaveURL("/projects?sort=memory")
      await page.getByRole("link", { name: "30 days" }).click()
      await expect(page).toHaveURL("/projects?sort=memory&period=30d")
      await page.reload()
      await expect(page.getByLabel("Sort by")).toHaveValue("memory")
      await expect(page.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page")
      await expect(rows(page).getByRole("link")).toHaveText(["Atlas Docs", "Harbor Cafe", "Old Journal", "Field Notes", "Spring Campaign"])
      await expectGood(page)

      await all(page).getByRole("link", { name: "Memory" }).click()
      await expect(page).toHaveURL("/usage?period=30d")
    })
  })
}

test("a click anywhere in a row opens the project, also on its numbers", async ({ page }) => {
  await page.goto("/projects")
  const line = rows(page).filter({ hasText: "Atlas Docs" }).getByRole("img", { name: /^Visits per day/ })
  const box = (await line.boundingBox())!
  await page.mouse.click(box.x + 10, box.y + 5)
  await expect(page).toHaveURL(/\/projects\/atlas-docs/)
})

test("numbers of a plugin that is off are gone", async ({ page }) => {
  await page.goto("/settings/plugins")
  await page.getByRole("switch", { name: "Analytics" }).click()
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Analytics" })).toHaveCount(0)
  await page.goto("/projects")
  await expect(all(page).getByRole("link")).toHaveText(["Memory", "Disk"])
  await expect(page.getByLabel("Sort by").getByRole("option")).toHaveText(["Name", "Memory", "Attacks"])
})

test("nothing blinks when the page reads itself again", async ({ page }) => {
  await page.goto("/projects?sort=visitors")
  await expect(all(page).getByRole("link")).toHaveCount(4)
  await expect(page.locator(".skeleton")).toHaveCount(0)
  await page.evaluate(() => {
    const seen = window as typeof window & { blinks: number }
    seen.blinks = 0
    new MutationObserver((changes) => {
      for (const { addedNodes } of changes)
        for (const node of addedNodes)
          if (node instanceof Element && (node.matches("li, .skeleton") || node.querySelector("li, .skeleton"))) seen.blinks += 1
    }).observe(document.querySelector("main")!, { childList: true, subtree: true })
  })
  // It does so every 30 seconds.
  await page.waitForResponse((answer) => answer.url().includes("/projects") && answer.request().headers().rsc === "1", { timeout: 45_000 })
  await page.waitForTimeout(2000)
  expect(await page.evaluate(() => (window as typeof window & { blinks: number }).blinks)).toBe(0)
})
