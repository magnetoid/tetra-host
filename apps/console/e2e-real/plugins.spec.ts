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
  await page.goto("/settings/plugins?from=mail")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/settings/plugins?from=mail")
  await expect(toggle(page, "Mail")).toBeVisible()
})

test("switches Domains and Mail off for a team, and back on", async ({ page, team }) => {
  await page.goto("/settings/plugins")
  await signIn(page, team.owner)
  await expect(menu(page, "Domains")).toBeVisible()
  expect(await ask(page, "/domains")).toEqual({ status: 200, body: [] })

  await toggle(page, "Domains").click()
  await page.getByRole("alertdialog", { name: "Mail needs Domains. Switch off both?" })
    .getByRole("button", { name: "Switch off both" }).click()
  await expect(menu(page, "Domains")).toHaveCount(0)
  await page.reload()
  await expect(toggle(page, "Domains")).not.toBeChecked()
  await expect(toggle(page, "Mail")).not.toBeChecked()
  await expect(menu(page, "Domains")).toHaveCount(0)
  expect(await ask(page, "/domains")).toMatchObject({ status: 404, body: { code: "plugin_disabled", plugin: "domains" } })

  await toggle(page, "Mail").click()
  await page.getByRole("alertdialog", { name: "Mail needs Domains. Switch on both?" })
    .getByRole("button", { name: "Switch on both" }).click()
  await expect(menu(page, "Domains")).toBeVisible()
  await page.reload()
  await expect(toggle(page, "Mail")).toBeChecked()
  expect((await ask(page, "/domains")).status).toBe(200)
})

test("a member sees the switches but can't use them", async ({ page, team }) => {
  await page.goto("/settings/plugins")
  await signIn(page, team.member)
  await expect(page.getByText("Only owners and admins can change plugins.")).toBeVisible()
  await expect(toggle(page, "Mail")).toBeDisabled()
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
    await page.goto("/settings/plugins")
    await signIn(page, team.owner)
    await expect(toggle(page, "Mail")).toBeVisible()
    await expect(toggle(page, "Analytics")).toHaveCount(0)
  } finally {
    await toggle(admin, "Analytics").click()
    await expect(admin.getByText("Analytics is on.")).toBeVisible()
  }
  await page.reload()
  await expect(toggle(page, "Analytics")).toBeChecked()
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
