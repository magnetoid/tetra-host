import { execFileSync } from "node:child_process"
import { mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"

import { expect, signIn, test } from "./start"

test("a domain for an app: its records, then proof that isn't there, then gone", async ({ page, browser, team }) => {
  const slug = `site-${Date.now()}`
  const folder = path.join(process.env.TETRA_TEST_FOLDER!, "git", "acme", slug)
  mkdirSync(folder, { recursive: true })
  writeFileSync(path.join(folder, "Dockerfile"), "FROM scratch\n")
  writeFileSync(path.join(folder, "hello.txt"), "It is running\n")
  const git = (...args: string[]) =>
    execFileSync("git", ["-C", folder, "-c", "user.name=Ada Lind", "-c", "user.email=ada@git.example", ...args])
  git("init", "--quiet", "--initial-branch=main")
  git("add", "--all")
  git("commit", "--quiet", "--message", "First version")

  await page.goto("/domains")
  await signIn(page, team.owner)
  await expect(page.getByText("No domains yet")).toBeVisible()
  await page.goto("/new/project")
  await page.getByLabel("Git repository").fill(`https://git.example/acme/${slug}`)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")).toContainText("Live since")

  const hostname = `www.${slug}.example`
  await page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name: "Domains" }).click()
  await expect(page.getByRole("link", { name: `${slug}.apps.example` })).toBeVisible()
  await page.getByRole("button", { name: "Add a domain" }).click()
  await page.getByLabel("Domain", { exact: true }).fill(hostname)
  await page.getByRole("button", { name: "Add domain" }).click()
  await expect(page.getByRole("group", { name: `TXT record for ${hostname}` })).toContainText(`_tetra-challenge.${hostname}`)
  await page.getByRole("button", { name: `Check again: ${hostname}` }).click()
  await expect(page.getByRole("list", { name: "Domains" }).getByRole("alert")).toContainText("TXT record")

  // Its domain's own page. No Cloudflare here, so the DNS is kept elsewhere.
  await page.goto("/domains")
  await page.getByRole("link", { name: `${slug}.example` }).click()
  await expect(page.getByRole("heading", { name: "The DNS of this domain is kept elsewhere." })).toBeVisible()
  await expect(page.getByRole("group", { name: `CNAME record for ${hostname}` })).toBeVisible()
  await page.getByRole("navigation", { name: "Domain" }).getByRole("link", { name: "Web" }).click()
  await expect(page.getByRole("list", { name: "Addresses" })).toContainText("Waiting for proof")

  // A member sees it without the buttons.
  const other = await browser.newPage()
  await other.goto(page.url())
  await signIn(other, team.member)
  await expect(other.getByRole("list", { name: "Addresses" })).toContainText(hostname)
  await expect(other.getByRole("button", { name: /Delete|Check/ })).toHaveCount(0)
  await other.close()

  await page.getByRole("button", { name: `Delete ${hostname}` }).click()
  await page.getByRole("alertdialog").getByRole("textbox").fill(hostname)
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click()
  await expect(page.getByText("No app opens at this domain yet.")).toBeVisible()
})
