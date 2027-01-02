import type { Page } from "@playwright/test"

import { expectGood } from "./good"
import { expect, test } from "./start"

const services = (page: Page) => page.getByRole("region", { name: "Services" })
const row = (page: Page, name: string) => services(page).getByRole("listitem").filter({ hasText: name })

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    test.use({ viewport: { width, height: 800 }, contextOptions: { reducedMotion: "reduce" } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("adds a database, backs it up and restores it, moves it to staging and removes it", async ({ page }) => {
      await page.goto("/projects/atlas-docs/overview")
      await page.getByRole("button", { name: "+ New service" }).click()
      await page.getByRole("menuitem", { name: /Database/ }).click()
      await page.getByLabel("Name").fill("orders")
      await expectGood(page)
      await page.getByRole("button", { name: "Create database" }).click()

      await expect(page.getByRole("heading", { level: 2, name: "orders" })).toBeVisible()
      await expect(page.getByText("PostgreSQL 17")).toBeVisible()
      await page.getByRole("button", { name: "Show connection details" }).click()
      const connection = page.getByRole("region", { name: "Connection" })
      await expect(connection.getByText("orders:5432", { exact: true })).toBeVisible()
      await expect(connection.getByText("sample-orders-password")).toHaveCount(0)
      await expectGood(page)

      const backups = page.getByRole("region", { name: "Backups" })
      await page.getByRole("button", { name: "Back up now" }).click()
      await expect(backups.getByRole("listitem")).toHaveCount(1)
      await backups.getByRole("button", { name: "Restore" }).click()
      const question = page.getByRole("alertdialog")
      await expect(question.getByRole("button", { name: "Restore" })).toBeDisabled()
      await expectGood(page)
      await question.getByLabel("Type orders to confirm").fill("orders")
      await question.getByRole("button", { name: "Restore" }).click()
      await expect(page.getByText("Restoring orders. It takes a few minutes.")).toBeVisible()

      await page.goto("/projects/atlas-docs/settings/general")
      // Picked at once, also before the page is ready: a choice must not be lost.
      const move = page.getByRole("region", { name: "Move a service" })
      await move.getByLabel("Service").selectOption({ label: "orders" })
      await move.getByLabel("Environment").selectOption({ label: "Staging" })
      await move.getByRole("button", { name: "Move" }).click()
      await expect(page.getByText("orders is in Atlas Docs, Staging now.")).toBeVisible()

      await page.goto("/projects/atlas-docs/overview?env=staging")
      await row(page, "orders").getByRole("button", { name: "Actions for orders" }).click()
      await page.getByRole("menuitem", { name: "Remove", exact: true }).click()
      await page.getByRole("alertdialog").getByLabel("Type orders to confirm").fill("orders")
      await page.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click()
      await expect(row(page, "orders")).toHaveCount(0)
    })

    test("installs a template, stops and starts it, and removes it keeping its data", async ({ page }) => {
      await page.goto("/new/template?project=harbor-cafe")
      await expect(page).toHaveURL("/marketplace?project=harbor-cafe")
      await page.getByLabel("Search apps").fill("blog")
      await expectGood(page)
      await page.getByRole("link", { name: "Ghost", exact: true }).click()
      await page.getByLabel("Name", { exact: true }).fill("cafe-blog")
      await page.getByRole("button", { name: "Install" }).click()
      await expect(page.getByText("Ghost is installed.")).toBeVisible({ timeout: 15_000 })
      await page.getByRole("link", { name: "Open project" }).click()
      await expect(page).toHaveURL("/projects/harbor-cafe/overview")

      await row(page, "cafe-blog").getByRole("button", { name: "Actions for cafe-blog" }).click()
      await page.getByRole("menuitem", { name: "Stop", exact: true }).click()
      const stop = page.getByRole("alertdialog", { name: "Stop cafe-blog?" })
      await expect(stop).toContainText("Nobody can open it until it is started again.")
      await expectGood(page)
      await stop.getByRole("button", { name: "Stop" }).click()
      await expect(page.getByRole("menu")).toHaveCount(0)
      await expect(row(page, "cafe-blog").getByText("Stopped")).toBeVisible()
      await row(page, "cafe-blog").getByRole("button", { name: "Actions for cafe-blog" }).click()
      await page.getByRole("menuitem", { name: "Start", exact: true }).click()
      await expect(page.getByRole("menu")).toHaveCount(0)
      await expect(row(page, "cafe-blog").getByText("Running")).toBeVisible()

      await row(page, "cafe-blog").getByRole("button", { name: "Actions for cafe-blog" }).click()
      await page.getByRole("menuitem", { name: "Remove", exact: true }).click()
      const question = page.getByRole("alertdialog")
      await expect(question.getByRole("checkbox", { name: "Also delete its data" })).not.toBeChecked()
      await expectGood(page)
      await question.getByLabel("Type cafe-blog to confirm").fill("cafe-blog")
      await question.getByRole("button", { name: "Remove" }).click()
      // While the question is open, nothing behind it can be found, so what is there now comes first.
      await expect(page.getByRole("region", { name: "Removed, its data is kept" })).toContainText("cafe-blog")
      await expect(page.getByRole("region", { name: "Apps", exact: true })).not.toContainText("cafe-blog")
    })
  })
}
