import { repository } from "./repository"
import { expect, PLATFORM_ADMIN, signIn, test } from "./start"

test("backups: set up by a platform admin, then made and restored by a team", async ({ page, browser, team }) => {
  const name = `shop${Date.now() % 100000}`
  const code = repository(name)
  code.commit("First version", { add: ["keeps-files"] })

  await page.goto("/projects")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/projects")
  await page.goto("/new/project")
  await page.getByLabel("Git repository").fill(code.address)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(page).toHaveURL(new RegExp(`/projects/${name}/apps/${name}/deployments`))
  await expect(page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")).toContainText("Live since")

  await page.goto(`/projects/${name}/settings/backups`)
  await expect(page.getByText("Backups aren't set up yet. Ask the platform's admin.")).toBeVisible()

  const admin = await browser.newPage()
  await admin.goto("/admin/backups")
  await signIn(admin, PLATFORM_ADMIN)
  await admin.getByRole("button", { name: "Make the recovery key" }).click()
  const shown = admin.getByRole("alertdialog", { name: "Your recovery key" })
  const key = await shown.getByRole("code").textContent()
  await shown.getByRole("button", { name: "Done" }).click()
  await admin.getByLabel("Type the key you wrote down").fill(key!)
  await admin.getByRole("button", { name: "Confirm" }).click()
  await expect(admin.getByText(/^Confirmed on/)).toBeVisible()
  await admin.reload()
  await expect(admin.getByText(key!)).toHaveCount(0)
  await admin.getByRole("button", { name: "Back up now" }).click()
  await expect(admin.getByText("On this server: Yes. Off the server: No.")).toBeVisible()

  await page.reload()
  await expect(page.getByText(/so the copies are only on this server/)).toBeVisible()
  await page.getByRole("table", { name: "Apps and their backups" }).getByRole("link", { name }).click()
  await expect(page).toHaveURL(`/projects/${name}/apps/${name}/settings/backups`)
  await page.getByRole("button", { name: "Back up now" }).click()
  const made = page.getByRole("region", { name: "All backups" }).getByRole("listitem")
  await expect(made).toHaveCount(1)
  await made.getByRole("button", { name: /^Restore/ }).click()
  const question = page.getByRole("alertdialog")
  await question.getByRole("textbox").fill(name)
  await question.getByRole("button", { name: "Restore" }).click()
  await expect(page.getByText(/^Restored on/)).toBeVisible()
  // What was there before the restore was kept too.
  await expect(made).toHaveCount(2)

  await admin.goto("/admin/audit-log")
  await expect(admin.getByRole("table", { name: "Events" }).getByText("backup.restore").first()).toBeVisible()
  await admin.close()
})
