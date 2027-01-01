import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { SAMPLE_REQUESTS } from "../src/sample/ai-apps"
import { expect, test } from "./start"

const SCREENS = {
  Projects: "/projects",
  Overview: "/projects/harbor-cafe/overview",
  "Overview after a failure": "/projects/field-notes/overview",
  "Overview as a map": "/projects/harbor-cafe/overview?view=map",
  "A map after a failure": "/projects/field-notes/overview?view=map",
  "A service beside the map": "/projects/harbor-cafe/overview?open=app:web",
  "An app": "/projects/harbor-cafe/apps/web/overview",
  "An app of many parts": "/projects/old-journal/apps/web/overview",
  Deployments: "/projects/field-notes/apps/web/deployments",
  "App log": "/projects/harbor-cafe/apps/web/logs",
  "Project changes": "/projects/harbor-cafe/activity",
  "Team activity": "/activity",
  "Your profile": "/account/profile",
  "AI apps": "/account/ai-apps",
  Variables: "/projects/harbor-cafe/apps/web/variables",
  "App git settings": "/projects/harbor-cafe/apps/web/settings/git",
  "App backups": "/projects/harbor-cafe/apps/web/settings/backups",
  "App volumes": "/projects/field-notes/apps/web/settings/volumes",
  "Remove an app": "/projects/old-journal/apps/web/settings/remove",
  Domains: "/domains",
  Marketplace: "/marketplace",
  "An app in the marketplace": "/marketplace?app=wordpress",
  "All analytics": "/analytics",
  "Analytics of some visitors": "/analytics?country=RS&show=sources",
  "An app's analytics": "/projects/harbor-cafe/analytics?show=failed",
  "DNS records": "/domains/harborcafe.example/dns",
  "DNS kept elsewhere": "/domains/oldshop.example/dns",
  "A domain's addresses": "/domains/harborcafe.example/web",
  "App domains": "/projects/field-notes/apps/web/domains",
  "Project DNS": "/projects/harbor-cafe/dns",
  "Project mail": "/projects/harbor-cafe/mail",
  "Project security": "/projects/field-notes/security",
  "New domain": "/new/domain?project=harbor-cafe",
  "New project": "/new/project",
  "New app in a project": "/new/project?project=harbor-cafe",
  "Project settings": "/projects/harbor-cafe/settings/general",
  "Project backups": "/projects/field-notes/settings/backups",
  Plugins: "/settings/plugins",
  "A plugin": "/settings/plugins/analytics",
  "Platform overview": "/admin/overview",
  "Platform accounts": "/admin/accounts",
  "Platform account": "/admin/accounts/harbor-cafe",
  "Platform admins": "/admin/admins",
  "Platform plans": "/admin/plans",
  "Platform AI credits": "/admin/ai-credits",
  "Platform backups": "/admin/backups",
  "Platform email": "/admin/email",
  "Platform audit log": "/admin/audit-log",
  "Platform plugins": "/admin/plugins",
  Members: "/settings/members",
  Webhooks: "/settings/notifications",
  "API keys": "/account/api-keys",
  "Sign in": "/auth/login",
  Register: "/auth/register",
  "Forgot password": "/auth/forgot",
  "New password": "/auth/reset#sample-reset",
  "New password, no link": "/auth/reset",
  "An invitation": "/auth/accept-invite?token=sample-i-lee",
  "An old invitation": "/auth/accept-invite?token=gone",
  "An AI app that asks": `/connect?${SAMPLE_REQUESTS["Claude Code"]}`,
  "An AI app that isn't known": "/connect?client_id=x",
  Status: "/status",
  Docs: "/docs",
  "A page of the docs": "/docs/deployment",
}

async function open(page: Page, path: string) {
  await page.goto(path)
  // While a window is open, the page behind it is hidden from screen readers, and its heading from this.
  await expect(page.getByRole("heading", { level: 1 }).or(page.getByRole("dialog")).first()).toBeVisible()
  // Cards load on their own.
  await expect(page.getByText("Loading", { exact: true })).toHaveCount(0)
}

async function expectToFit(page: Page) {
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
}

for (const theme of ["light", "dark"]) {
  for (const [name, path] of Object.entries(SCREENS)) {
    test(`${name} has no accessibility problems in ${theme}`, async ({ page, context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
      await open(page, path)
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme)
      for (const width of [1280, 375]) {
        await page.setViewportSize({ width, height: 900 })
        const { violations } = await new AxeBuilder({ page }).analyze()
        const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
        expect(serious.map((v) => [v.id, width, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
      }
    })
  }
}

/** Forms that open with a button. */
const FORMS: [name: string, path: string, button: string, shows: string][] = [
  ["A new mailbox", "/projects/harbor-cafe/mail", "Add mailbox", "Address"],
  ["A new DNS record", "/domains/harborcafe.example/dns", "Add a record", "Type"],
  ["Two-step sign-in", "/account/profile", "Set up two-step sign-in", "Type the 6 digits the app shows."],
]

for (const [name, path, button, shows] of FORMS) {
  test(`${name} has no accessibility problems and fits`, async ({ page, context, baseURL }) => {
    for (const theme of ["light", "dark"]) {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
      await page.setViewportSize({ width: 1280, height: 900 })
      await open(page, path)
      await page.getByRole("button", { name: button, exact: true }).click()
      await expect(page.getByLabel(shows, { exact: true }).first()).toBeVisible()
      for (const width of [1280, 375]) {
        await page.setViewportSize({ width, height: 900 })
        const { violations } = await new AxeBuilder({ page }).analyze()
        const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
        expect(serious.map((v) => [v.id, theme, width, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
        await expectToFit(page)
      }
    }
  })
}

test("an app in the marketplace opens over the page", async ({ page }) => {
  await open(page, SCREENS["An app in the marketplace"])
  await expect(page.getByRole("dialog")).toBeVisible()
})

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 740 } })

  for (const [name, path] of Object.entries(SCREENS)) {
    test(`${name} fits`, async ({ page }) => {
      await open(page, path)
      await expectToFit(page)
    })
  }

  test("the buttons of a tall window stay in sight with the keyboard open", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 420 })
    await open(page, "/projects/old-journal/apps/web/settings/remove")
    await page.getByRole("button", { name: /^Remove/ }).last().click()
    const window_ = page.getByRole("alertdialog")
    for (const name of ["Cancel", "Remove"]) await expect(window_.getByRole("button", { name, exact: true })).toBeInViewport({ ratio: 1 })
    await window_.getByRole("textbox").focus()
    await expect(window_.getByRole("textbox")).toBeInViewport({ ratio: 1 })
  })

  test("a refusal in one long word fits", async ({ page }) => {
    await open(page, "/projects/harbor-cafe/settings/general")
    await page.route("**/api/proxy/**", (route) =>
      route.request().method() === "PATCH" ? route.fulfill({ status: 422, json: { detail: "x".repeat(300) } }) : route.continue())
    await page.getByLabel("Name", { exact: true }).fill("Harbor")
    await page.getByRole("button", { name: "Save changes" }).click()
    await expect(page.getByText("x".repeat(300))).toBeVisible()
    await expectToFit(page)
  })

  test("a very long name fits too", async ({ page, request }) => {
    // It opens every screen.
    test.slow()
    for (const project of ["harbor-cafe", "field-notes"]) {
      const answer = await request.patch(`/api/proxy/console/projects/${project}/settings/general`, {
        data: { name: "x".repeat(120) },
      })
      expect(answer.ok()).toBe(true)
    }
    for (const path of Object.values(SCREENS)) {
      await open(page, path)
      await expectToFit(page)
    }
  })
})

test("deploys with the keyboard only", async ({ page }) => {
  await open(page, "/projects/harbor-cafe/apps/web/overview")
  const deploy = page.getByRole("button", { name: "Deploy", exact: true })
  for (let i = 0; i < 30 && !(await deploy.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab")
  }
  await expect(deploy).toBeFocused()
  expect(await deploy.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe("none")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/deployments\?id=/)
})

test.describe("a project that is hard to show", () => {
  const project = "/projects/hard-case"
  const long = "customer-notifications-background-worker"
  test.beforeEach(async ({ request }) => {
    expect((await request.post("/api/sample/reset?hard-case")).status()).toBe(204)
  })

  for (const width of [1280, 375]) {
    test(`fits at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const domains = ["many-records.example/dns", "many-records.example/web", "unreadable.example/dns"].map((d) => `/domains/${d}`)
      const tabs = ["overview", "deployments", "domains", "settings/remove"].map((tab) => `${project}/apps/${long}/${tab}`)
      for (const path of ["/projects", ...domains, ...tabs, `${project}/overview`, `${project}/settings/general`]) {
        await open(page, path)
        await expectToFit(page)
      }
      await page.getByRole("button", { name: "Delete project" }).click()
      await expectToFit(page)
    })

    test(`everything in the band can be clicked at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await open(page, `${project}/apps/${long}/overview`)
      const buttons = page.getByRole("group", { name: "Versions in the last 30 days" }).getByRole("button")
      await expect(buttons).toHaveCount(3)
      for (const button of await buttons.all()) {
        expect((await button.boundingBox())!.width).toBeGreaterThan(5)
        await button.click()
        await expect(button).toHaveAttribute("aria-pressed", "true")
      }
    })
  }

  test("a long name fits in a question", async ({ page, request }) => {
    const name = "northlight_spring_campaign_2027_landing_page"
    await request.patch("/api/proxy/console/projects/spring-campaign/settings/general", { data: { name } })
    await page.setViewportSize({ width: 375, height: 740 })
    await open(page, "/projects/spring-campaign/settings/general")
    await page.getByRole("button", { name: "Delete project" }).click()
    const dialog = page.getByRole("alertdialog")
    await expect(dialog).toBeVisible()
    expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  })
})
