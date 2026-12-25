import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

const LOGS = "/projects/harbor-cafe/apps/web/logs"
const output = (page: Page) => page.getByRole("region", { name: "Output" })
const lines = (page: Page) => output(page).locator("[data-line]")

/** Whether what is around the log can still be reached. */
const reachable = (page: Page) => page.locator('a[href="#content"]').evaluate((link) => !link.closest("[inert]"))

/** The first line that can be seen, and how far it is from the top. */
const inView = (page: Page) =>
  output(page).evaluate((box) => {
    const top = box.getBoundingClientRect().top
    const line = [...box.querySelectorAll<HTMLElement>("[data-line]")].find((el) => el.getBoundingClientRect().top >= top + 40)!
    return { key: line.dataset.line, at: Math.round(line.getBoundingClientRect().top - top) }
  })

test("stays where the person reads while lines come and go", async ({ page }) => {
  await page.goto(LOGS)
  await expect(lines(page)).toHaveCount(500)
  await expect(lines(page).last()).toBeInViewport()
  await output(page).evaluate((box) => { box.scrollTop = 600 })
  await expect(page.getByRole("button", { name: "Go to the end" })).toBeVisible()
  const before = await inView(page)
  const newest = await lines(page).last().getAttribute("data-line")
  await expect(lines(page).last()).not.toHaveAttribute("data-line", newest!)
  expect(await inView(page)).toEqual(before)

  await output(page).evaluate((box) => { box.scrollTop = 0 })
  await page.getByRole("button", { name: "Load older lines" }).click()
  await expect(lines(page)).toHaveCount(1500)
  await expect.poll(() => output(page).evaluate((box) => box.scrollTop)).toBeGreaterThan(1000)

  await page.getByRole("button", { name: "Go to the end" }).click()
  await expect(lines(page).last()).toBeInViewport()
  await expect(page.getByRole("button", { name: "Go to the end" })).toHaveCount(0)
})

for (const [width, colorScheme] of [[1280, "light"], [375, "dark"]] as const) {
  test(`one line and the full screen are accessible at ${width} px, ${colorScheme}`, async ({ page, context, baseURL }) => {
    await context.addCookies([{ name: "tetra-theme", value: colorScheme, url: baseURL! }])
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`${LOGS}?level=error`)
    await expect(lines(page).first()).toBeAttached()
    await page.getByRole("button", { name: "Pause" }).click()
    await page.getByRole("button", { name: "Full screen" }).click()
    const pane = (await output(page).boundingBox())!
    expect(pane.width).toBeGreaterThan(width - 50)
    expect(await reachable(page)).toBe(false)
    const check = async () => {
      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => [v.id, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
    }
    await check()
    await lines(page).last().click()
    await expect(page.getByRole("dialog", { name: "Log line" })).toBeVisible()
    await check()
    await page.keyboard.press("Escape")
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await page.keyboard.press("Escape")
    await expect.poll(() => reachable(page)).toBe(true)
  })
}

test("downloads what is shown", async ({ page }) => {
  await page.goto(`${LOGS}?level=error`)
  await expect(lines(page).first()).toBeAttached()
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download these lines" }).click()])
  expect(file.suggestedFilename()).toMatch(/-logs\.txt$/)
})
