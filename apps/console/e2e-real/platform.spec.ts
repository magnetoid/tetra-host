import { expect, PLATFORM_ADMIN, signIn, test } from "./start"

test("a platform admin suspends an account and finds it in the audit log", async ({ page, team }) => {
  await page.goto("/admin")
  await signIn(page, PLATFORM_ADMIN)
  await expect(page).toHaveURL("/admin/overview")
  await expect(page.getByRole("region", { name: "Health" }).getByText("Control plane API")).toBeVisible()
  await expect(page.getByRole("region", { name: "Providers" }).getByText("Cloudflare")).toBeVisible()

  const sections = page.getByRole("navigation", { name: "Platform admin" })
  await sections.getByRole("link", { name: "Accounts" }).click()
  // Every test's team is called Acme.
  const row = page.getByRole("table", { name: "Accounts" }).getByRole("row").filter({ hasText: team.slug })
  await row.getByRole("button", { name: "Suspend Acme" }).click()
  await page.getByRole("alertdialog", { name: "Suspend Acme?" }).getByRole("button", { name: "Suspend" }).click()
  await expect(row.getByText("Suspended")).toBeVisible()

  await sections.getByRole("link", { name: "Audit log" }).click()
  await page.getByLabel("Action").fill("tenant.suspend")
  await page.getByRole("button", { name: "Filter" }).click()
  // The team's own events name it too, until the filter's answer is here.
  const events = page.getByRole("table", { name: "Events" }).getByRole("row").filter({ hasText: team.slug })
  await expect(events).toHaveCount(1)
  await expect(events).toContainText("tenant.suspend")
  const file = await page.request.get("/api/audit-export?action=tenant.suspend")
  expect(file.headers()["content-type"]).toContain("text/csv")
  expect(await file.text()).toContain(team.slug)
})

test("plans and credit are kept by the real backend", async ({ page, team }) => {
  await page.goto("/admin/plans")
  await signIn(page, PLATFORM_ADMIN)
  await page.getByRole("button", { name: "New plan" }).click()
  for (const [label, text] of [
    ["Key", team.slug], ["Name", team.slug], ["Price", "9.5"], ["Apps", "2"], ["Domains", "3"], ["vCPU", "1"],
    ["Memory (MB)", "1024"], ["Disk (MB)", "4096"],
  ]) await page.getByLabel(label, { exact: true }).fill(text)
  await page.getByRole("button", { name: "Save" }).click()
  const plan = page.getByRole("list", { name: "Plans" }).getByRole("listitem").filter({ hasText: team.slug })
  await expect(plan).toContainText("$9.50")
  await expect(plan).toContainText("2 apps, 3 domains, no mailboxes")

  // The address from before.
  await page.goto("/admin/teams")
  await expect(page).toHaveURL("/admin/accounts")
  const row = page.getByRole("table", { name: "Accounts" }).getByRole("row").filter({ hasText: team.slug })
  await row.getByRole("button", { name: "Change plan of Acme" }).click()
  const asked = page.getByRole("alertdialog", { name: "Change plan of Acme" })
  await asked.getByLabel("Plan").selectOption(`${team.slug}: 2 apps, no mailboxes`)
  await asked.getByRole("button", { name: "Change plan" }).click()
  await expect(page.getByText(`Acme is on ${team.slug} now`)).toBeVisible()
  await expect(asked).toHaveCount(0)

  // Every test's team is called Acme.
  const who = `Acme (${team.slug})`
  await page.goto("/admin/ai-credits")
  await page.getByLabel(`Credit to add to ${who}, in dollars`).fill("12.5")
  await page.getByRole("button", { name: `Add credit to ${who}` }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Add credit" }).click()
  await expect(page.getByText(`${who} now has $12.50`)).toBeVisible()
})

test("a team's owner has no platform admin", async ({ page, team }) => {
  await page.goto("/admin/accounts")
  await signIn(page, team.owner)
  await expect(page.getByText("Only platform admins can open this page.")).toBeVisible()
  await expect(page.getByRole("table", { name: "Accounts" })).toHaveCount(0)
  expect((await page.request.get("/api/audit-export")).status()).toBe(403)
})
