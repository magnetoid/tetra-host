import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

async function expectGood(page: Page) {
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 })
    const { violations } = await new AxeBuilder({ page }).analyze()
    expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => [v.id, width])).toEqual([])
    const [content, seen] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
    expect(content).toBe(seen)
  }
  await page.setViewportSize({ width: 1280, height: 900 })
}

test("from nothing to an app that is deployed from GitHub", async ({ page }) => {
  await page.goto("/new/project")
  await expect(page.getByLabel("Git repository")).toBeVisible()
  await page.getByRole("link", { name: "From GitHub" }).click()
  await page.getByRole("link", { name: "Set up GitHub" }).click()
  await page.getByRole("button", { name: "Set up GitHub" }).click()
  await expect(page.getByText("GitHub is set up. Teams can connect now.")).toBeVisible()
  await expect(page.getByText("Nothing yet. GitHub reports the next push.")).toBeVisible()
  await expectGood(page)

  await page.goto("/new/project")
  await page.getByRole("button", { name: "Connect GitHub" }).click()
  await expect(page.getByText("GitHub is connected.")).toBeVisible()
  await expect(page).toHaveURL(/\/new\/project/)
  await expectGood(page)
  await page.getByLabel("Find a repository").fill("booking")
  await expect(page.getByRole("listitem").filter({ hasText: "northlight/" })).toHaveCount(1)
  await page.getByRole("button", { name: "Options for northlight/booking-calendar" }).click()
  await expect(page.getByRole("dialog")).toBeVisible()
  await expectGood(page)
  await page.getByRole("button", { name: "Cancel" }).click()
  await page.getByRole("button", { name: "Deploy northlight/booking-calendar" }).click()
  await expect(page).toHaveURL(/\/projects\/booking-calendar\/apps\/booking-calendar\/deployments\?id=/)

  await page.goto("/projects/booking-calendar/apps/booking-calendar/settings/git")
  await expect(page.getByText(/reads through your team's connection/)).toBeVisible()
  await expectGood(page)

  await page.goto("/settings/github")
  await expect(page.getByText("Apps: booking-calendar")).toBeVisible()
  await expectGood(page)
  await page.getByRole("button", { name: "Disconnect northlight" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Disconnect" }).click()
  await expect(page.getByText("Your team hasn't connected GitHub yet.")).toBeVisible()
})

test("an app with a webhook of its own moves over", async ({ page }) => {
  await page.goto("/admin/github")
  await page.getByRole("button", { name: "Set up GitHub" }).click()
  await expect(page.getByText("GitHub is set up. Teams can connect now.")).toBeVisible()
  await page.goto("/projects/harbor-cafe/apps/web/settings/git")
  await page.getByRole("button", { name: "Connect GitHub" }).click()
  await expect(page.getByText("GitHub is connected.")).toBeVisible()
  await expect(page).toHaveURL(/harbor-cafe\/apps\/web\/settings\/git/)
  await page.getByRole("button", { name: "Use the connection" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Done" }).click()
  await expect(page.getByRole("button", { name: "Stop using the connection" })).toBeVisible()
  await expect(page.getByRole("region", { name: "Deploy on push" })).toHaveCount(0)
})
