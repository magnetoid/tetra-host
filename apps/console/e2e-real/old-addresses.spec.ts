import { expect, signIn, test } from "./start"

test("old addresses still lead somewhere", async ({ page, team }) => {
  await page.goto("/monitors")
  await expect(page).toHaveURL("/auth/login?next=%2Fsettings%2Fuptime")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/settings/uptime")
  const now = {
    "/ai": "/settings/ai-access", "/jobs": "/settings/cron-jobs", "/marketplace/plans": "/settings/add-ons",
    "/storage": "/settings/storage", "/team": "/settings/members", "/account": "/account/profile",
    "/databases": "/projects", "/dashboard": "/projects", "/deploys": "/projects", "/logs": "/projects",
    "/tenants": "/admin/accounts", "/apps": "/marketplace", "/mail": "/domains", "/mail/mailboxes": "/domains",
    "/dns/records": "/domains", "/classic": "/projects", "/classic/mail": "/projects",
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
