import { expect, signIn, test } from "./start"

test("one sign-in for both dashboards, and the way there and back", async ({ page, team }) => {
  const failed: string[] = []
  page.on("response", (r) => {
    if (r.status() === 404 || r.status() >= 500) failed.push(`${r.status()} ${new URL(r.url()).pathname}`)
  })
  // Signed in here, a screen this console doesn't have opens in the classic one.
  await page.goto("/settings/add-ons")
  await signIn(page, team.owner)
  await expect(page.getByRole("heading", { name: "Add-ons" })).toBeVisible()
  await page.goto("/classic/marketplace")
  await expect(page).toHaveURL("/classic/marketplace")
  await page.goto("/classic/domains")
  await expect(page.getByRole("heading", { level: 1, name: "Domains" })).toBeVisible()

  // Its own links, and what it asks for after loading.
  const answer = page.waitForResponse((r) => new URL(r.url()).pathname.startsWith("/classic/api/proxy/"))
  await page.getByRole("navigation", { name: "Team menu" }).getByRole("link", { name: "Members" }).click()
  await expect(page).toHaveURL("/classic/team")
  await page.reload()
  expect((await answer).status()).toBe(200)

  await page.getByRole("link", { name: "New console" }).click()
  await expect(page).toHaveURL("/projects")
  expect(failed).toEqual([])
})

test("old addresses still lead somewhere", async ({ page, team }) => {
  await page.goto("/monitors")
  await expect(page).toHaveURL(/\/classic\/auth\/login/)
  // The address an identity provider has on file.
  await page.goto("/auth/sso/callback?error=denied")
  await expect(page).toHaveURL(/^http:\/\/localhost:3101\/classic\/auth\/login\?sso_error=/)
  await page.goto("/projects")
  await signIn(page, team.owner)
  await expect(page.getByRole("heading", { level: 1, name: "Projects" })).toBeVisible()
  await page.goto("/monitors")
  await expect(page).toHaveURL("/classic/monitors")
  // Screens this console has now.
  await page.goto("/account")
  await expect(page).toHaveURL("/account/profile")
  for (const address of ["databases", "dashboard", "deploys", "logs"]) {
    await page.goto(`/${address}`)
    await expect(page, address).toHaveURL("/projects")
  }
  await page.goto("/tenants")
  await expect(page).toHaveURL("/admin/teams")
  await page.goto("/apps")
  await expect(page).toHaveURL("/new/template")
  // A database nobody knows: its page can't be found, so Projects.
  await page.goto("/databases/not-a-database")
  await expect(page).toHaveURL("/projects")
  // A domain's mail is its Mail tab here now.
  await page.goto("/domains/acme.example/mail")
  await expect(page).toHaveURL("/domains/acme.example/mail")
  await page.goto("/mail/mailboxes")
  await expect(page).toHaveURL("/domains")
  await page.goto("/dns/records")
  await expect(page).toHaveURL("/domains")
  await page.goto("/auth/accept-invite?token=nothing")
  await expect(page).toHaveURL("/classic/auth/accept-invite?token=nothing")
})

test("signing out of the classic dashboard signs out of both", async ({ page, team }) => {
  await page.goto("/projects")
  await signIn(page, team.owner)
  await page.getByRole("link", { name: "Classic dashboard" }).click()
  await expect(page).toHaveURL("/classic/dashboard")
  await page.locator("header").getByRole("button").last().click()
  await page.getByRole("button", { name: "Log out" }).click()
  await expect(page).toHaveURL("/auth/login")
  await page.goto("/projects")
  await expect(page).toHaveURL(/\/auth\/login/)
})
