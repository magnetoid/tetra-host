import type { Page } from "@playwright/test"

import { repository } from "./repository"
import { appsInFreePlan, expect, signIn, test } from "./start"

const state = (page: Page) => page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")
const tab = (page: Page, name: string) => page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name })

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
  await expect(page.getByRole("definition").getByRole("link", { name: `${slug}.apps.example` })).toBeVisible()
  await expect(page.getByText(/^Live since \d+ \w+$/)).toBeVisible()

  // It builds, but stops as soon as it starts. Visitors never get it.
  code.commit("Prices in euro", { add: ["broken"] })
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByText("The new version stopped right after it started.", { exact: true })).toBeVisible()
  await expect(page.getByText("Visitors still see the old version.")).toBeVisible()
  await expect(page.getByRole("region", { name: "Build log" })).toContainText("Error: no such table")
  await tab(page, "Logs").click()
  await expect(page.getByRole("region", { name: "Output" })).toContainText("First version is running")

  code.commit("Prices in euro, fixed", { remove: ["broken"] })
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByRole("heading", { level: 2, name: "Prices in euro, fixed" })).toBeVisible()
  await expect(state(page)).toContainText("Live since")

  await page.getByRole("list", { name: "Deployments" }).getByRole("link", { name: /First version/ }).click()
  await page.getByRole("button", { name: "Roll back to this version" }).click()
  await expect(state(page)).toContainText("Rollback, live since")
  await tab(page, "Logs").click()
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

  await page.goto(`/projects/${slug}/apps/${slug}/settings/health-check`)
  await page.getByLabel("Page to check").fill("/nothing-here")
  await page.getByLabel("Give up after").fill("2")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Changes saved")).toBeVisible()
  await page.getByRole("button", { name: "Deploy", exact: true }).click()
  await expect(page.getByText(/didn't pass its health check within 2 seconds: \/nothing-here answered 404/).first()).toBeVisible()

  await page.goto(`/projects/${slug}/apps/${slug}/settings/health-check`)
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
  await page.getByLabel("Git repository").fill(`https://github.com/acme/${slug}`)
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

test.describe("in a team that may have two apps", () => {
  test.beforeEach(({ request }) => appsInFreePlan(request, 2))
  test.afterEach(({ request }) => appsInFreePlan(request, 1))

  test("a project with an app, a database and one more app, by keyboard and by old links", async ({ page, team }) => {
    const slug = `store-${Date.now() % 1000000}`
    const [code, second] = [repository(slug), repository(`${slug}-api`)]
    code.commit("First version")
    second.commit("The first api")
    await page.goto("/new/project")
    await signIn(page, team.owner)
    await page.getByLabel("Git repository").fill(code.address)
    await page.getByRole("button", { name: "Deploy" }).click()
    await expect(state(page)).toContainText("Live since")
    const first = new URL(page.url()).searchParams.get("id")!

    const add = async (what: RegExp) => {
      await page.goto(`/projects/${slug}/overview`)
      await page.getByRole("button", { name: "+ New service" }).click()
      await page.getByRole("menuitem", { name: what }).click()
      await expect(page.getByText(`Goes to ${slug}, Production.`)).toBeVisible()
    }
    await add(/^Database/)
    await page.getByLabel("Name").fill("orders")
    await page.getByRole("button", { name: "Create database" }).click()
    await expect(page).toHaveURL(new RegExp(`/projects/${slug}/databases/`))
    await add(/^App from Git/)
    await page.getByLabel("Git repository").fill(second.address)
    await page.getByRole("button", { name: "Deploy" }).click()
    await expect(page).toHaveURL(new RegExp(`/projects/${slug}/apps/${slug}-api/deployments`))
    await expect(state(page)).toContainText("Live since")

    await page.goto(`/projects/${slug}/overview`)
    const apps = page.getByRole("region", { name: "Apps", exact: true })
    await expect(apps.getByText(/^Live since/)).toHaveCount(2)
    await expect(page.getByRole("region", { name: "Databases" }).getByRole("link", { name: "orders" })).toBeVisible()
    await apps.getByRole("link", { name: `${slug}-api`, exact: true }).click()

    // Every tab opens with the keyboard, and stays with this app.
    for (const [name, address] of [["Deployments", "deployments"], ["Logs", "logs"], ["Domains", "domains"], ["Variables", "variables"], ["Settings", "settings/git"], ["Overview", "overview"]]) {
      await tab(page, name).press("Enter")
      // Deployments adds the id of the chosen one.
      await expect(page).toHaveURL(new RegExp(`/projects/${slug}/apps/${slug}-api/${address}(\\?id=[\\w-]+)?$`))
      await expect(tab(page, name)).toHaveAttribute("aria-current", "page")
    }

    // Addresses from before apps had pages.
    await page.goto(`/projects/${slug}/deployments?id=${first}`)
    await expect(page).toHaveURL(`/projects/${slug}/apps/${slug}/deployments?id=${first}`)
    await expect(page.getByRole("heading", { level: 2, name: "First version" })).toBeVisible()
    await page.goto(`/projects/${slug}/variables?app=${slug}-api`)
    await expect(page).toHaveURL(`/projects/${slug}/apps/${slug}-api/variables`)

    // Its own page removes it, and leads back to the project.
    await page.goto(`/projects/${slug}/apps/${slug}-api/settings/remove`)
    await page.getByRole("button", { name: "Remove app" }).click()
    const dialog = page.getByRole("alertdialog")
    await dialog.getByLabel(`Type ${slug}-api to confirm`).fill(`${slug}-api`)
    await dialog.getByRole("button", { name: "Remove" }).click()
    await expect(page).toHaveURL(`/projects/${slug}/overview`)
    await expect(apps.getByRole("listitem")).toHaveCount(1)
  })
})
