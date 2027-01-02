import { expect, signIn, test } from "./start"

test("an app is installed into a project of its own, and its installation can be read later", async ({ page, team }) => {
  await page.goto("/marketplace?app=uptime-kuma")
  await signIn(page, team.owner)
  const shown = page.getByRole("dialog", { name: "Uptime Kuma" })
  await shown.getByLabel("Name of the new project").fill("Watch")
  await shown.getByLabel("Name", { exact: true }).fill(`${team.slug}-kuma`)
  await shown.getByRole("button", { name: "Install" }).click()
  await expect(shown.getByText("Installing Uptime Kuma…")).toBeVisible()
  await expect(shown.getByRole("region", { name: "Installation log" })).toContainText("looking whether it keeps running")
  await expect(shown.getByText("Uptime Kuma is installed.")).toBeVisible({ timeout: 30_000 })
  await shown.getByRole("link", { name: "Open project" }).click()
  await expect(page).toHaveURL("/projects/watch/overview")
  await page.goto(`/projects/watch/apps/${team.slug}-kuma/deployments`)
  await expect(page.getByRole("region", { name: "Installation log" })).toContainText("✓")
  await expect(page.getByRole("list", { name: "Steps" }).getByRole("listitem")).toHaveText([/^Prepare/, /^Download/, /^Start/, /^Check/])
})
