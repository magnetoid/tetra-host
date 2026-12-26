import { expect, signIn, test } from "./start"

test("one sign-in for both dashboards, and the way there and back", async ({ page, team }) => {
  const failed: string[] = []
  page.on("response", (r) => {
    if (r.status() === 404 || r.status() >= 500) failed.push(`${r.status()} ${new URL(r.url()).pathname}`)
  })
  // Signed in here, the classic one is open too.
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
  await expect(page).toHaveURL("/auth/login?next=%2Fsettings%2Fuptime")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/settings/uptime")
  const now = {
    "/ai": "/settings/ai-access", "/jobs": "/settings/cron-jobs", "/marketplace": "/settings/add-ons",
    "/storage": "/settings/storage", "/team": "/settings/members", "/account": "/account/profile",
    "/databases": "/projects", "/dashboard": "/projects", "/deploys": "/projects", "/logs": "/projects",
    "/tenants": "/admin/accounts", "/apps": "/new/template", "/mail": "/domains", "/mail/mailboxes": "/domains",
    "/dns/records": "/domains",
    // Nobody knows these, so their pages can't be found.
    "/databases/not-a-database": "/projects", "/apps/not-an-app/metrics": "/projects",
    // A domain's mail is its Mail tab here now.
    "/domains/acme.example/mail": "/domains/acme.example/mail",
  }
  for (const [old, address] of Object.entries(now)) {
    await page.goto(old)
    await expect(page, old).toHaveURL(address)
  }
  expect((await page.request.get("/api/health")).status()).toBe(200)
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
