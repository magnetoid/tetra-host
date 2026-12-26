import type { Page } from "@playwright/test"

import { expect, PLATFORM_ADMIN, signIn, test } from "./start"

const menu = (page: Page, name: string) => page.getByRole("navigation", { name: "Main" }).getByRole("link", { name })
const toggle = (page: Page, name: string) => page.getByRole("switch", { name, exact: true })
/** What the browser's own requests get. */
const ask = (page: Page, path: string) =>
  page.evaluate(async (p) => {
    const answer = await fetch(`/api/proxy${p}`)
    return { status: answer.status, body: (await answer.json()) as unknown }
  }, path)

test("signs in, and says why when the password is wrong", async ({ page, team }) => {
  await page.goto("/projects")
  await expect(page).toHaveURL(/\/auth\/login\?next=%2Fprojects$/)
  await signIn(page, team.owner, "not-the-password")
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("Invalid credentials.")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/projects")
  await expect(page.getByRole("button", { name: /Olive Owner/ })).toBeVisible()
  // No invented projects on a real backend.
  await expect(page.getByRole("link", { name: "Add your first project" })).toBeVisible()
  await expect(page.getByRole("link", { name: "Platform admin" })).toHaveCount(0)
  // Scripts on the page can't read the session.
  expect(await page.evaluate(() => document.cookie)).not.toContain("tetra_host_console_session")
})

test("opens the page that was asked for after signing in", async ({ page, team }) => {
  await page.goto("/settings/members?from=mail")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/settings/members?from=mail")
  await expect(page.getByText(team.owner).first()).toBeVisible()
})

test("switches Analytics off for the admin's own team, and back on", async ({ page }) => {
  await page.goto("/settings/plugins")
  await signIn(page, PLATFORM_ADMIN)
  await expect(menu(page, "Analytics")).toBeVisible()
  expect((await ask(page, "/console/analytics")).status).toBe(200)

  await toggle(page, "Analytics").click()
  await expect(menu(page, "Analytics")).toHaveCount(0)
  await page.reload()
  await expect(toggle(page, "Analytics")).not.toBeChecked()
  await expect(menu(page, "Analytics")).toHaveCount(0)
  expect(await ask(page, "/console/analytics")).toMatchObject({ status: 404, body: { code: "plugin_disabled", plugin: "analytics" } })

  await toggle(page, "Analytics").click()
  await expect(menu(page, "Analytics")).toBeVisible()
  await page.reload()
  await expect(toggle(page, "Analytics")).toBeChecked()
  expect((await ask(page, "/console/analytics")).status).toBe(200)
})

test("Domains and Mail are part of the system and have no switch", async ({ page }) => {
  await page.goto("/settings/plugins")
  await signIn(page, PLATFORM_ADMIN)
  await expect(toggle(page, "Uptime")).toBeVisible()
  await expect(toggle(page, "Domains")).toHaveCount(0)
  await expect(toggle(page, "Mail")).toHaveCount(0)
  await expect(menu(page, "Domains")).toBeVisible()
})

test("each plugin has a page with settings the server keeps", async ({ page }) => {
  await page.goto("/settings/plugins")
  await signIn(page, PLATFORM_ADMIN)
  await page.getByRole("link", { name: "Analytics settings" }).click()
  await expect(page).toHaveURL("/settings/plugins/analytics")
  const addresses = page.getByLabel("Don't count visits from")
  await page.getByLabel("Keep numbers for").selectOption("30 days")
  await addresses.fill("office")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("Don't count visits from: office isn't an IP address.")
  await addresses.fill("203.0.113.7")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved")).toBeVisible()
  await page.reload()
  await expect(addresses).toHaveValue("203.0.113.7")
  await expect(page.getByLabel("Keep numbers for")).toHaveValue("30")
  await page.goto("/activity")
  await expect(page.getByText(/changed the settings of/).first()).toBeVisible()
})

test("a team never sees plugins", async ({ page, team }) => {
  await page.goto("/settings/plugins")
  await signIn(page, team.owner)
  await expect(page.getByText("This page isn't available.")).toBeVisible()
  await expect(page.getByRole("switch")).toHaveCount(0)
  await page.goto("/settings")
  await expect(page).toHaveURL("/settings/general")
  await expect(page.getByRole("link", { name: "Plugins" })).toHaveCount(0)
  expect((await ask(page, "/plugins")).status).toBe(403)
  await page.goto("/admin/plugins")
  await expect(page.getByText("Only platform admins can open this page.")).toBeVisible()
})

test("a plugin the platform switched off is gone for every team", async ({ page, browser, team }) => {
  const elsewhere = await browser.newContext()
  const admin = await elsewhere.newPage()
  await admin.goto("/admin/plugins")
  await signIn(admin, PLATFORM_ADMIN)
  await toggle(admin, "Analytics").click()
  await admin.getByRole("alertdialog", { name: "Switch off Analytics for every team?" })
    .getByRole("button", { name: "Switch off" }).click()
  await expect(admin.getByText("Analytics is off. Its data is kept.")).toBeVisible()
  try {
    await page.goto("/projects")
    await signIn(page, team.owner)
    await expect(menu(page, "Domains")).toBeVisible()
    await expect(menu(page, "Analytics")).toHaveCount(0)
  } finally {
    await toggle(admin, "Analytics").click()
    await expect(admin.getByText("Analytics is on.")).toBeVisible()
  }
  await page.reload()
  await expect(menu(page, "Analytics")).toBeVisible()
  await elsewhere.close()
})

test("signs out", async ({ page, team }) => {
  await page.goto("/projects")
  await signIn(page, team.owner)
  await page.getByRole("button", { name: /Olive Owner/ }).click()
  await page.getByRole("menuitem", { name: "Sign out" }).click()
  await expect(page).toHaveURL(/\/auth\/login$/)
  await page.goto("/projects")
  await expect(page).toHaveURL(/\/auth\/login\?next=%2Fprojects$/)
})
