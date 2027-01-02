import type { Page } from "@playwright/test"

import { expectGood } from "./good"
import { expect, test } from "./start"

/** What only those may press who aren't limited. */
const CHANGES = /^(Deploy|Cancel deployment|Roll back|Try again|Make live|Activity|Explain|New project|Add variable|Add a domain|Restart|Stop)/

const openChoice = async (page: Page) => {
  await page.goto("/settings/members")
  await page.getByRole("button", { name: "Change what Jon Park can reach" }).click()
  return page.getByRole("dialog", { name: "What Jon Park can reach" })
}

test("an owner chooses what a member can reach", async ({ page }) => {
  const form = await openChoice(page)
  await form.getByText("Only what I choose").click()
  await form.getByText("Look at it Harbor Cafe").click()
  await form.getByText("Look after its mail Harbor Cafe").click()
  await form.getByText("Look at it Atlas Docs").click()
  await form.getByRole("button", { name: "Save" }).click()
  await expect(form).toBeHidden()
  const jon = page.getByRole("table", { name: "People in the team" }).getByRole("row").filter({ hasText: "Jon Park" })
  await expect(jon).toContainText("Atlas Docs, Harbor Cafe and its mail")
  // Back to everything, and what was chosen is gone.
  await page.getByRole("button", { name: "Change what Jon Park can reach" }).click()
  await form.getByText("Everything in this account").click()
  await form.getByRole("button", { name: "Save" }).click()
  await expect(jon).toContainText("Everything")
})

for (const [name, width, scheme] of [["on a wide screen", 1280, "light"], ["in the dark", 1280, "dark"], ["on a phone", 360, "light"]] as const) {
  test(`choosing looks good ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.emulateMedia({ colorScheme: scheme })
    const form = await openChoice(page)
    await form.getByText("Only what I choose").click()
    await expect(form.getByRole("table", { name: "Projects they can use" })).toBeVisible()
    await expectGood(page)
    await form.getByRole("button", { name: "Cancel" }).click()
    await page.getByRole("radio", { name: "Only what I choose" }).check()
    await expectGood(page)
  })
}

test("the choice can be made with the keyboard", async ({ page }) => {
  const form = await openChoice(page)
  await form.getByRole("radio", { name: "Everything in this account" }).focus()
  await page.keyboard.press("ArrowDown")
  await expect(form.getByRole("radio", { name: "Only what I choose" })).toBeChecked()
  await page.keyboard.press("Tab")
  await expect(form.getByRole("checkbox").first()).toBeFocused()
  await page.keyboard.press("Space")
  await expect(form.getByRole("checkbox").first()).toBeChecked()
  await page.keyboard.press("Escape")
  await expect(form).toBeHidden()
  await expect(page.getByRole("button", { name: "Change what Jon Park can reach" })).toBeFocused()
})

test.describe("somebody who was given some projects", () => {
  test.beforeEach(async ({ request }) => {
    expect((await request.post("/api/sample/reset?limited")).status()).toBe(204)
  })

  test("lands on the mail of a project when that is what they have of it", async ({ page }) => {
    await page.goto("/projects")
    await page.getByRole("link", { name: "Field Notes" }).click()
    await expect(page).toHaveURL(/\/projects\/field-notes\/mail$/)
    await expect(page.getByRole("button", { name: "Add mailbox" })).toBeVisible()
    await expect(page.getByRole("button", { name: "Stop mail for this domain" })).toHaveCount(0)
    await expectGood(page)
  })

  // The sample refuses by the panel's own rules, so a page that asks for what they can't have shows itself here.
  test("finds nothing that leads nowhere", async ({ page }) => {
    test.setTimeout(600_000)
    const wrong: string[] = []
    page.on("response", (r) => {
      if ([403, 404, 500].includes(r.status()) && r.url().startsWith("http://localhost")) wrong.push(`${r.status()} ${r.url()} on ${page.url()}`)
    })
    // One of each kind is enough: the same page for another deployment, period or part.
    const kindOf = (link: string) => link.replace(/([?&](?!app|env|view|mail)[^=&]+)=[^&]*/g, "$1")
    const seen = new Set<string>()
    const left = ["/projects"]
    while (left.length > 0) {
      const at = left.shift()!
      if (seen.has(kindOf(at))) continue
      seen.add(kindOf(at))
      await page.goto(at)
      await expect(page.getByRole("main")).toBeVisible()
      await page.waitForLoadState("networkidle")
      for (const words of ["couldn't be loaded", "isn't available", "Something went wrong", "You can use only", "Only platform admins"]) {
        if (await page.getByText(words).count()) wrong.push(`"${words}" on ${at}`)
      }
      const offered = await page.getByRole("button", { name: CHANGES }).allInnerTexts()
      if (offered.length) wrong.push(`offers ${offered.join(", ")} on ${at}`)
      const links = await page.locator("a[href^='/']").evaluateAll((all) => all.map((a) => a.getAttribute("href")!.split("#")[0]))
      left.push(...links.filter((link) => !/^\/(api|auth)\//.test(link)))
    }
    expect(wrong).toEqual([])
    expect(seen.size).toBeGreaterThan(15)
  })

  test("gets a plain answer on a page that isn't theirs", async ({ page }) => {
    for (const path of ["/settings/members", "/projects/harbor-cafe/settings/git", "/domains", "/activity", "/projects/atlas-docs/mail"]) {
      await page.goto(path)
      await expect(page.getByRole("link", { name: /^(Go to|Back to|All) / }).first(), path).toBeVisible()
    }
  })
})
