import type { Page } from "@playwright/test"

import { expect, LIST, test } from "./start"

const detail = (page: Page) => page.getByRole("region", { name: "Chosen deployment" })
/** The tabs of an app's page. */
const app = (page: Page) => page.getByRole("navigation", { name: "App", exact: true })
const menu = (page: Page) => page.getByRole("navigation", { name: "Main" })

test("deploys a project and puts it live", async ({ page, context, baseURL }) => {
  await context.addCookies([{ ...LIST, url: baseURL! }])
  await page.goto("/projects")
  await page.getByRole("link", { name: "Harbor Cafe" }).click()
  await page.getByRole("region", { name: "Apps" }).getByRole("link", { name: "web", exact: true }).click()
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page).toHaveURL(/\/projects\/harbor-cafe\/apps\/web\/deployments\?id=d\d+$/)
  await expect(detail(page).getByRole("status")).toHaveText("Deploying now")
  await expect(detail(page).getByRole("status")).toHaveText(/^Live since/)
  const name = await detail(page).getByRole("heading").innerText()
  await app(page).getByRole("link", { name: "Overview" }).click()
  await expect(page.getByRole("definition").filter({ hasText: name })).toBeVisible()
})

test("keeps the old version when the new one fails its health check", async ({ page }) => {
  // An address from before apps had pages.
  await page.goto("/projects/atlas-docs/deployments?app=api")
  await expect(page).toHaveURL("/projects/atlas-docs/apps/api/deployments")
  const list = page.getByRole("list", { name: "Deployments" })
  const live = await list.getByRole("link", { name: /Live since/ }).innerText()
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(detail(page).getByText("The new version didn't answer its health check.")).toBeVisible()
  await expect(detail(page).getByText(/Visitors still see the old version\./)).toBeVisible()
  expect(await list.getByRole("link", { name: /Live since/ }).innerText()).toBe(live)
})

test("rolls back from the band", async ({ page }) => {
  await page.goto("/projects/harbor-cafe/apps/web/overview")
  await page.getByRole("button", { name: /^Allergy labels on the menu, live from/ }).click()
  await page.getByRole("button", { name: "Roll back to this version" }).click()
  await expect(detail(page).getByRole("heading")).toHaveText("Allergy labels on the menu")
  await expect(detail(page).getByRole("status")).toHaveText(/^Rollback, live since/)
})

test("tries a failed build again", async ({ page }) => {
  await page.goto("/projects/field-notes/apps/web/overview")
  await page.getByRole("button", { name: /failed on/ }).click()
  await page.getByRole("link", { name: "See what went wrong" }).click()
  await expect(detail(page).getByText("The build stopped: a module is missing.")).toBeVisible()
  await detail(page).getByRole("button", { name: "Try again" }).click()
  await expect(detail(page).getByRole("status")).toHaveText(/^Live since/)
})

test("switches a plugin off and on, and the panel follows", async ({ page }) => {
  await page.goto("/settings/plugins")
  await page.getByRole("switch", { name: "Analytics" }).click()
  await expect(menu(page).getByRole("link", { name: "Analytics" })).toHaveCount(0)

  await page.goto("/analytics")
  await expect(page.getByRole("heading", { name: "This page isn't available. Its plugin may be switched off." })).toBeVisible()
  await page.goto("/projects/harbor-cafe/overview")
  const tabs = page.getByRole("navigation", { name: "Project", exact: true })
  // DNS and Mail are part of the system.
  for (const name of ["DNS", "Mail"]) await expect(tabs.getByRole("link", { name })).toBeVisible()
  await expect(tabs.getByRole("link", { name: "Analytics" })).toHaveCount(0)

  await page.goto("/settings/plugins")
  await page.getByRole("switch", { name: "Analytics" }).click()
  await expect(menu(page).getByRole("link", { name: "Analytics" })).toBeVisible()
  await page.goto("/projects/harbor-cafe/overview")
  await expect(tabs.getByRole("link", { name: "Analytics" })).toBeVisible()
})

test("makes a preview live", async ({ page, context, baseURL }) => {
  await context.addCookies([{ ...LIST, url: baseURL! }])
  await page.goto("/projects/harbor-cafe/overview")
  await page.getByRole("button", { name: "Production" }).click()
  await page.getByRole("menuitem", { name: /new-menu/ }).click()
  await expect(page).toHaveURL(/env=/)
  await page.getByRole("region", { name: "Apps" }).getByRole("link", { name: "web", exact: true }).click()
  await expect(page.getByText("You're looking at the new-menu branch.")).toBeVisible()
  await page.getByRole("button", { name: "Make it live" }).click()
  await expect(detail(page).getByRole("status")).toHaveText(/^From a preview, live since/)
})

test("shows on Projects and Overview that a version is on its way, until it is live", async ({ page, context, baseURL }) => {
  await context.addCookies([{ ...LIST, url: baseURL! }])
  await page.goto("/projects/harbor-cafe/apps/web/overview")
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page).toHaveURL(/deployments\?id=/)
  await app(page).getByRole("link", { name: "Overview" }).click()
  await expect(page.getByText(/^Deploying now:/)).toBeVisible()
  await page.goto("/projects/harbor-cafe/overview")
  await expect(page.getByRole("region", { name: "Apps" })).toContainText("Deploying now")
  await menu(page).getByRole("link", { name: "Projects" }).click()
  const row = page.getByRole("listitem").filter({ hasText: "Harbor Cafe" })
  await expect(row).toContainText("Deploying now")
  await expect(row).toContainText("Winter drinks")
  await expect(row).toContainText("Live since")
})

test("a platform admin removes a plugin for everyone", async ({ page }) => {
  await page.goto("/projects")
  await page.getByRole("link", { name: "Platform admin" }).click()
  await expect(page).toHaveURL("/admin/overview")
  await page.getByRole("navigation", { name: "Platform admin" }).getByRole("link", { name: "Plugins" }).click()
  await page.getByRole("switch", { name: "Usage and billing" }).click()
  await page.getByRole("alertdialog", { name: "Switch off Usage and billing for every team?" }).getByRole("button", { name: "Switch off" }).click()
  await expect(page.getByText("Usage and billing is off. Its data is kept.")).toBeVisible()
  const menu = page.getByRole("navigation", { name: "Main" })
  await expect(menu.getByRole("link", { name: "Usage" })).toHaveCount(0)
  await menu.getByRole("link", { name: "Settings" }).click()
  await expect(page.getByRole("switch", { name: "Uptime" })).toBeVisible()
  await expect(page.getByRole("switch", { name: "Usage and billing" })).toHaveCount(0)
})

// Unit tests draw server and client parts together, so only a real server shows what can't pass between them.
for (const [plugin, address, title] of [
  ["uptime", "uptime", "Uptime checks"], ["cron", "cron-jobs", "Cron jobs"], ["storage", "storage", "Buckets"],
  ["ai", "ai-access", "AI keys"],
]) {
  test(`team settings moves what belongs to no project: ${address}`, async ({ page, request }) => {
    // Some start switched off.
    expect((await request.put(`/api/proxy/plugins/${plugin}`, { data: { enabled: true } })).ok()).toBe(true)
    await page.goto(`/settings/${address}`)
    await expect(page.getByRole("heading", { level: 2, name: `${title} in no project` })).toBeVisible()
    const rows = page.getByRole("list", { name: `${title} in no project` }).getByRole("listitem")
    await expect(rows.first()).toBeVisible()
    const before = await rows.count()
    await rows.first().getByRole("button", { name: "Move" }).click()
    await expect(page.getByText(/ is now in /)).toBeVisible()
    await expect(rows).toHaveCount(before - 1)
  })
}

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 740 } })

  test("a menu that scrolls shows the page you are on", async ({ page }) => {
    await page.goto("/admin/audit-log")
    const menu = page.getByRole("navigation", { name: "Platform admin" })
    await expect(menu.getByRole("link", { name: "Audit log" })).toBeInViewport({ ratio: 1 })
    await menu.getByRole("link", { name: "Plugins" }).click()
    await expect(page).toHaveURL("/admin/plugins")
    await expect(menu.getByRole("link", { name: "Plugins" })).toBeInViewport({ ratio: 1 })
  })
})

test("the audit log is saved as a file, and a refusal is said on the page", async ({ page }) => {
  await page.goto("/admin/audit-log")
  const button = page.getByRole("button", { name: "Download as CSV" })
  const started = page.waitForEvent("download")
  await button.click()
  expect((await started).suggestedFilename()).toBe("audit-log.csv")
  await page.route("**/api/audit-export", (route) => route.fulfill({ status: 503, json: { detail: "The server is down." } }))
  await button.click()
  await expect(page.getByText("The server is down.")).toBeVisible()
  await expect(page).toHaveURL("/admin/audit-log")
})

test("a closed dialog gives the keyboard back to its button", async ({ page }) => {
  await page.goto("/admin/plans")
  const archive = page.getByRole("button", { name: "Archive Pro" })
  await archive.press("Enter")
  await expect(page.getByRole("alertdialog", { name: "Archive Pro?" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(archive).toBeFocused()
})
