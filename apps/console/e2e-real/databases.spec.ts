import type { Page } from "@playwright/test"

import { expect, signIn, test } from "./start"

/** Through the console's own proxy, as the person signed in. */
const send = (page: Page, path: string, method: string, body?: object) =>
  page.evaluate(
    async ([p, m, b]) => {
      const answer = await fetch(`/api/proxy${p}`, {
        method: m, headers: b ? { "Content-Type": "application/json" } : {}, body: b ? JSON.stringify(b) : undefined,
      })
      return answer.status
    },
    [path, method, body] as const,
  )
const services = (page: Page) => page.getByRole("region", { name: "Services" })

/** The switch moves at once, and the panel follows when the server has saved it. */
async function turn(page: Page) {
  const saved = page.waitForResponse((r) => r.request().method() === "PUT" && r.url().endsWith("/plugins/databases"))
  await page.getByRole("switch", { name: "Databases", exact: true }).click()
  expect((await saved).ok()).toBe(true)
}

test("a Postgres in a project: its page, a backup, and in the way of deleting the project", async ({ page, team }) => {
  const project = `cafe-${Date.now()}`
  const name = `orders${Date.now() % 100000}`
  await page.goto("/projects")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/projects")
  expect(await send(page, `/teams/${team.slug}/projects`, "POST", { name: project })).toBe(200)

  await page.goto(`/new/database?project=${project}`)
  await page.getByLabel("Name").fill(name)
  await page.getByRole("button", { name: "Create database" }).click()
  await expect(page.getByRole("heading", { level: 2, name })).toBeVisible()
  await expect(page.getByText("PostgreSQL 17")).toBeVisible()
  await expect(page.getByText("Running", { exact: true })).toBeVisible()

  const backups = page.getByRole("region", { name: "Backups" })
  await page.getByRole("button", { name: "Back up now" }).click()
  await expect(backups.getByRole("listitem")).toHaveCount(1)
  await expect(backups.getByText("Failed")).toHaveCount(0)
  await expect(backups.getByRole("button", { name: "Restore" })).toBeVisible()

  // Switched off, the database leaves the panel; switched on, it is back.
  await page.goto("/settings/plugins")
  await turn(page)
  await expect(page.getByRole("switch", { name: "Databases", exact: true })).not.toBeChecked()
  await page.goto(`/projects/${project}/overview?view=list`)
  await expect(services(page).getByText(name)).toHaveCount(0)
  // With nothing else in it, the project looks empty.
  await page.getByRole("button", { name: "+ New service" }).first().click()
  await expect(page.getByRole("menuitem", { name: /App from Git/ })).toBeVisible()
  await expect(page.getByRole("menuitem", { name: /Database/ })).toHaveCount(0)
  await page.keyboard.press("Escape")
  await page.goto(`/projects/${project}/settings`)
  await expect(page.getByRole("link", { name: "Database backups" })).toHaveCount(0)
  await page.goto("/settings/plugins")
  await turn(page)
  await expect(page.getByRole("switch", { name: "Databases", exact: true })).toBeChecked()
  await page.goto(`/projects/${project}/overview?view=list`)
  await expect(services(page).getByRole("link", { name })).toBeVisible()

  await page.goto(`/projects/${project}/settings/general`)
  await page.getByRole("button", { name: "Delete project" }).click()
  const inTheWay = page.getByRole("main").getByRole("alert")
  await expect(inTheWay).toContainText("Remove everything in this project first.")
  await expect(inTheWay.getByRole("link", { name })).toBeVisible()

  await page.goto(`/projects/${project}/overview?view=list`)
  await services(page).getByRole("link", { name }).click()
  await page.getByRole("button", { name: "Remove database" }).click()
  await page.getByRole("alertdialog").getByLabel(`Type ${name} to confirm`).fill(name)
  await page.getByRole("alertdialog").getByRole("button", { name: "Remove database" }).click()
  await expect(page).toHaveURL(`/projects/${project}/overview`)
  await expect(services(page).getByRole("region", { name: "Databases" })).toHaveCount(0)

  await page.goto(`/projects/${project}/settings/general`)
  await page.getByRole("button", { name: "Delete project" }).click()
  await page.getByRole("alertdialog").getByRole("textbox").fill(project)
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete project" }).click()
  await expect(page).toHaveURL("/projects")
})
