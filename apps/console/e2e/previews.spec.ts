import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

const APP = "/projects/harbor-cafe/apps/web/settings"
/** Each planned screen: its address, its title, and a button that opens a window, where there is one. */
const SCREENS: [path: string, title: string, opens?: string][] = [
  ["/settings/access", "Roles and access", "Harbor Cafe, Field Notes, projects of Ada Lind"],
  ["/settings/sign-in", "Sign-in rules", "Sign out everywhere"],
  ["/settings/alerts", "Alerts"],
  ["/settings/billing", "Billing", "Change plan"],
  ["/settings/company", "Company sign-in"],
  ["/admin/recovery", "Recovery", "Bring it back"],
  ["/admin/servers", "Servers", "Move Harbor Cafe, web"],
  ["/admin/resellers", "Resellers", "Add a reseller"],
  ["/admin/branding", "Branding"],
  ["/admin/availability", "Availability", "Tell customers"],
  ["/projects/harbor-cafe/settings/approvals", "Approvals"],
  [`${APP}/wordpress`, "WordPress and files"],
]
/** Where pictures of them go, for somebody who wants to look: `PICTURES=dir`. */
const PICTURES = process.env.PICTURES

async function expectToBeWell(page: Page, width: number) {
  const { violations } = await new AxeBuilder({ page }).analyze()
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious.map((v) => [v.id, width, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
}

test("planned screens wait until a platform admin switches them on", async ({ page }) => {
  await page.goto("/settings/access")
  await expect(page.getByRole("heading", { name: "Roles and access" })).toHaveCount(0)
  await page.goto("/admin/plugins")
  const on = page.getByRole("switch", { name: "Enterprise previews" })
  await expect(on).not.toBeChecked()
  await on.click()
  await expect(on).toBeChecked()
  await expect(page.getByRole("navigation", { name: "Platform admin" }).getByRole("link", { name: "Servers" })).toBeVisible()
})

test.describe("switched on", () => {
  test.beforeEach(async ({ request }) => {
    expect((await request.put("/api/proxy/admin/plugins/previews", { data: { enabled: true } })).ok()).toBe(true)
  })

  for (const theme of ["light", "dark"]) {
    for (const [path, title, opens] of SCREENS) {
      test(`${title} is marked as a preview, has no accessibility problems and fits in ${theme}`, async ({ page, context, baseURL }) => {
        await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
        for (const width of [1280, 375]) {
          await page.setViewportSize({ width, height: 900 })
          await page.goto(path)
          await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible()
          await expect(page.getByText("nothing is saved and nothing changes")).toBeVisible()
          // The frame around an app's page loads on its own.
          await expect(page.getByText("Loading", { exact: true })).toHaveCount(0)
          await expectToBeWell(page, width)
          const name = `${path.split("/").at(-1)}-${theme}-${width}`
          if (PICTURES) await page.screenshot({ path: `${PICTURES}/${name}.png`, fullPage: true })
          if (!opens) continue
          await page.getByRole("button", { name: opens, exact: true }).click()
          await expect(page.getByRole("dialog").or(page.getByRole("alertdialog"))).toBeVisible()
          await expectToBeWell(page, width)
          if (PICTURES) await page.screenshot({ path: `${PICTURES}/${name}-window.png` })
        }
      })
    }
  }
})
