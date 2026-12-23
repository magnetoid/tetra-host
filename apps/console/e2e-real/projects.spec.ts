import { execFileSync } from "node:child_process"
import { mkdirSync, rmSync, writeFileSync } from "node:fs"
import path from "node:path"

import type { Page } from "@playwright/test"

import { expect, signIn, test } from "./start"

/** A repository on this machine, which the backend reaches as https://git.example/acme/{name}. */
function repository(name: string) {
  const folder = path.join(process.env.TETRA_TEST_FOLDER!, "git", "acme", name)
  const git = (...args: string[]) =>
    execFileSync("git", ["-C", folder, "-c", "user.name=Ada Lind", "-c", "user.email=ada@git.example", ...args])
  mkdirSync(folder, { recursive: true })
  git("init", "--quiet", "--initial-branch=main")
  return {
    address: `https://git.example/acme/${name}`,
    commit(message: string, { add = [], remove = [] }: { add?: string[]; remove?: string[] } = {}) {
      writeFileSync(path.join(folder, "Dockerfile"), "FROM scratch\n")
      writeFileSync(path.join(folder, "hello.txt"), `${message} is running\n`)
      for (const file of add) writeFileSync(path.join(folder, file), "")
      for (const file of remove) rmSync(path.join(folder, file))
      git("add", "--all")
      git("commit", "--quiet", "--message", message)
    },
  }
}

const state = (page: Page) => page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")
const tab = (page: Page, name: string) => page.getByRole("navigation", { name: "Project" }).getByRole("link", { name })

test("a project from Git: online, a broken version, back to an older one", async ({ page, browser, team }) => {
  const slug = `shop-${Date.now()}`
  const code = repository(slug)
  code.commit("First version")

  await page.goto("/projects")
  await signIn(page, team.owner)
  await page.getByRole("link", { name: "Add your first project" }).click()
  await page.getByLabel("Git repository").fill(code.address)
  await expect(page.getByLabel("Project name")).toHaveValue(slug)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(state(page)).toContainText("Live since")
  await expect(page.getByRole("heading", { level: 2, name: "First version" })).toBeVisible()
  await expect(page.getByRole("list", { name: "Steps" }).getByRole("listitem")).toHaveCount(4)
  await tab(page, "Overview").click()
  await expect(page.getByRole("link", { name: `${slug}.apps.example` })).toBeVisible()
  await expect(page.getByText("Running", { exact: true })).toBeVisible()

  // It builds, but stops as soon as it starts. Visitors never get it.
  code.commit("Prices in euro", { add: ["broken"] })
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByText("The new version stopped right after it started.", { exact: true })).toBeVisible()
  await expect(page.getByText("Visitors still see the old version.")).toBeVisible()
  await expect(page.getByRole("region", { name: "Build log" })).toContainText("Error: no such table")
  await tab(page, "Activity").click()
  await expect(page.getByRole("region", { name: "Output" })).toContainText("First version is running")

  code.commit("Prices in euro, fixed", { remove: ["broken"] })
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByRole("heading", { level: 2, name: "Prices in euro, fixed" })).toBeVisible()
  await expect(state(page)).toContainText("Live since")

  await page.getByRole("list", { name: "Deployments" }).getByRole("link", { name: /First version/ }).click()
  await page.getByRole("button", { name: "Roll back to this version" }).click()
  await expect(state(page)).toContainText("Rollback, live since")
  await tab(page, "Activity").click()
  await expect(page.getByRole("region", { name: "Output" })).toContainText("First version is running")

  // A build that fails says why.
  code.commit("Import prices", { add: ["unbuildable"] })
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(state(page)).toContainText("Failed")
  await expect(page.getByRole("region", { name: "Build log" })).toContainText("csv-parse")

  // Something is still in it, so it can't be deleted.
  await page.goto(`/projects/${slug}/settings/general`)
  await page.getByRole("button", { name: "Delete project" }).click()
  await expect(page.getByText("Remove everything in this project first.")).toBeVisible()

  const elsewhere = await browser.newContext()
  const stranger = await elsewhere.newPage()
  await stranger.goto(`/projects/${slug}/overview`)
  await signIn(stranger, "platform@tetra.example")
  await expect(stranger.getByText("Project not found.")).toBeVisible()
  await elsewhere.close()
})

test("variables and settings are kept, and secrets stay secret", async ({ page, team }) => {
  const slug = `site-${Date.now()}`
  const code = repository(slug)
  code.commit("First version")
  await page.goto("/new/project")
  await signIn(page, team.owner)
  await page.getByLabel("Git repository").fill(code.address)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(state(page)).toContainText("Live since")

  await tab(page, "Variables").click()
  await page.getByRole("button", { name: "Paste many" }).click()
  await page.getByLabel("Paste your .env file").fill("API_KEY=hush-hush\nGREETING=\"Hello $you\"")
  await page.getByRole("button", { name: "Save all" }).click()
  await expect(page.getByRole("list", { name: "Variables" }).getByRole("listitem")).toHaveCount(2)
  await page.reload()
  await expect(page.getByText("Secret, not shown")).toHaveCount(2)
  expect(await page.content()).not.toContain("hush-hush")

  await page.goto(`/projects/${slug}/settings/health-check`)
  await page.getByLabel("Page to check").fill("/nothing-here")
  await page.getByLabel("Give up after").fill("2")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved")).toBeVisible()
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByText(/didn't pass its health check within 2 seconds: \/nothing-here answered 404/).first()).toBeVisible()

  await page.goto(`/projects/${slug}/settings/health-check`)
  await page.getByLabel("Page to check").fill("/health")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved")).toBeVisible()
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(state(page)).toContainText("Live since")
})

test("a project whose first version never ran can be deleted, but not by a member", async ({ page, browser, team }) => {
  const slug = `try-${Date.now()}`
  repository(slug).commit("First version", { add: ["unbuildable"] })
  await page.goto("/new/project")
  await signIn(page, team.owner)
  await page.getByLabel("Git repository").fill(`https://git.example/acme/${slug}`)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(page.getByText(/Nothing is online yet/)).toBeVisible()

  const remove = async (who: Page) => {
    await who.goto(`/projects/${slug}/settings/general`)
    await who.getByRole("button", { name: "Delete project" }).click()
    const dialog = who.getByRole("alertdialog")
    await dialog.getByLabel(/Type .* to confirm/).fill(slug)
    await dialog.getByRole("button", { name: "Delete project" }).click()
  }
  const elsewhere = await browser.newContext()
  const member = await elsewhere.newPage()
  await member.goto("/projects")
  await signIn(member, team.member)
  await expect(member.getByRole("link", { name: slug })).toBeVisible()
  await remove(member)
  await expect(member.getByText("Only team owners and admins can change projects.")).toBeVisible()
  await elsewhere.close()
  await remove(page)
  await expect(page.getByRole("link", { name: "Add your first project" })).toBeVisible()
})
