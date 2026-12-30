import type { Page } from "@playwright/test"

import { expectGood } from "./good"
import { expect, test } from "./start"

const header = (page: Page) => page.locator("header").filter({ has: page.getByRole("heading", { level: 1 }) })
const item = (page: Page, name: string) => page.getByRole("menuitem", { name, exact: true })

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    test.use({ viewport: { width, height: 800 }, contextOptions: { reducedMotion: "reduce" } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("restarts an app from Git, and stops and starts it, with the keyboard alone", async ({ page }) => {
      await page.goto("/projects/harbor-cafe/apps/web/overview")
      const more = header(page).getByRole("button", { name: "Actions for web" })
      await more.focus()
      await page.keyboard.press("Enter")
      await expect(item(page, "Restart")).toBeVisible()
      await expectGood(page, { menu: true })
      await item(page, "Restart").press("Enter")
      await expect(page.getByRole("menu")).toHaveCount(0)
      await expect(page.getByText(/web.*restart/i).first()).toBeVisible()

      await more.press("Enter")
      await item(page, "Stop").press("Enter")
      const question = page.getByRole("alertdialog", { name: "Stop web?" })
      await expect(question).toContainText("The next deployment or rollback starts it too.")
      await expectGood(page)
      await page.keyboard.press("Escape")
      await expect(question).toHaveCount(0)
      await expect(header(page)).toContainText("Live since")

      await more.press("Enter")
      await item(page, "Stop").press("Enter")
      await question.getByRole("button", { name: "Stop" }).press("Enter")
      await expect(header(page)).toContainText("Stopped")
      await more.press("Enter")
      await item(page, "Start").press("Enter")
      await expect(header(page)).toContainText("Live since")
    })

    test("says that a changed variable waits, and applies it without newer code", async ({ page }) => {
      await page.goto("/projects/harbor-cafe/apps/web/variables")
      await expect(page.getByRole("button", { name: "Apply changes" })).toHaveCount(0)
      await page.getByRole("button", { name: "Add variable" }).click()
      await page.getByRole("textbox", { name: "Name", exact: true }).fill("GREETING")
      await page.getByRole("textbox", { name: "Value", exact: true }).fill("hello")
      await page.getByRole("button", { name: "Save", exact: true }).click()
      await expect(page.getByText(/^Your changes wait\./)).toBeVisible()
      await expectGood(page)
      await page.getByRole("button", { name: "Apply changes" }).click()
      await expect(page).toHaveURL(/deployments\?id=/)
      await expect(page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")).toHaveText(/^Live since/)
      await page.goto("/projects/harbor-cafe/apps/web/variables")
      await expect(page.getByText("GREETING")).toBeVisible()
      await expect(page.getByText(/^Your changes wait\./)).toHaveCount(0)
    })

    test("goes from one project to another and from one service to the next", async ({ page }) => {
      await page.goto("/projects/harbor-cafe/activity")
      await page.getByRole("button", { name: "Other projects" }).click()
      await expect(item(page, "Atlas Docs")).toBeVisible()
      await expectGood(page, { menu: true })
      await item(page, "Atlas Docs").click()
      await expect(page).toHaveURL("/projects/atlas-docs/activity")
      const path = page.getByRole("navigation", { name: "Breadcrumbs" })
      await expect(path.getByRole("listitem")).toHaveText(["Projects", /Atlas Docs/, /Activity/])
      await page.goto("/projects/atlas-docs/apps/web/logs")
      await page.getByRole("button", { name: "Other services" }).click()
      await expect(item(page, "api")).toBeVisible()
      await expectGood(page, { menu: true })
      await item(page, "api").click()
      await expect(page).toHaveURL("/projects/atlas-docs/apps/api/overview")
      await expect(path.getByRole("listitem")).toHaveText(["Projects", /Atlas Docs/, /api/, /Overview/])
      await path.getByRole("link", { name: "Atlas Docs" }).click()
      await expect(page).toHaveURL("/projects/atlas-docs/overview")
    })
  })
}
