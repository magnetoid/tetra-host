import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

const SCREENS = {
  Projects: "/projects",
  Overview: "/projects/harbor-cafe/overview",
  Deployments: "/projects/field-notes/deployments",
  "Project settings": "/projects/harbor-cafe/settings/general",
  Plugins: "/settings/plugins",
}

async function open(page: Page, path: string) {
  await page.goto(path)
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
  // Cards load on their own.
  await expect(page.getByText("Loading", { exact: true })).toHaveCount(0)
}

async function expectToFit(page: Page) {
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
}

for (const theme of ["light", "dark"]) {
  for (const [name, path] of Object.entries(SCREENS)) {
    test(`${name} has no accessibility problems in ${theme}`, async ({ page, context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
      await open(page, path)
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme)
      for (const width of [1280, 375]) {
        await page.setViewportSize({ width, height: 900 })
        const { violations } = await new AxeBuilder({ page }).analyze()
        const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
        expect(serious.map((v) => [v.id, width, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
      }
    })
  }
}

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 740 } })

  for (const [name, path] of Object.entries(SCREENS)) {
    test(`${name} fits`, async ({ page }) => {
      await open(page, path)
      await expectToFit(page)
    })
  }

  test("a very long name fits too", async ({ page, request }) => {
    for (const project of ["harbor-cafe", "field-notes"]) {
      const answer = await request.patch(`/api/proxy/console/projects/${project}/settings/general`, {
        data: { name: "x".repeat(120) },
      })
      expect(answer.ok()).toBe(true)
    }
    for (const path of Object.values(SCREENS)) {
      await open(page, path)
      await expectToFit(page)
    }
  })
})

test("deploys with the keyboard only", async ({ page }) => {
  await open(page, "/projects/harbor-cafe/overview")
  const deploy = page.getByRole("button", { name: "Deploy", exact: true })
  for (let i = 0; i < 30 && !(await deploy.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab")
  }
  await expect(deploy).toBeFocused()
  expect(await deploy.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe("none")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/deployments\?id=/)
})
