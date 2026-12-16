import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"

import { expect, test } from "./start"

/** It fits, and people who can't see it can use it. */
async function expectGood(page: Page) {
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
  const { violations } = await new AxeBuilder({ page }).analyze()
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious.map((v) => [v.id, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
}

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    // A notice that is still fading in has less contrast.
    test.use({ viewport: { width, height: 800 }, contextOptions: { reducedMotion: "reduce" } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("connects a domain to a project, and gives it up", async ({ page }) => {
      await page.goto("/projects/harbor-cafe/domains")
      await page.getByRole("button", { name: "Add a domain" }).click()
      await page.getByLabel("Domain", { exact: true }).fill("menu.oldshop.example")
      await expectGood(page)
      await page.getByRole("button", { name: "Add domain" }).click()
      const row = page.getByRole("list", { name: "Domains" }).getByRole("listitem").filter({ hasText: "menu.oldshop.example" })
      await expect(row.getByText("Waiting for proof")).toBeVisible()
      await expect(row.getByRole("group", { name: "TXT record for menu.oldshop.example" })).toContainText("_tetra-challenge.menu.oldshop.example")
      await expectGood(page)

      const check = row.getByRole("button", { name: "Check again: menu.oldshop.example" })
      await check.click()
      await expect(row.getByRole("alert")).toContainText("TXT record not found yet.")
      await check.click()
      await expect(row.getByText("Connecting", { exact: true })).toBeVisible()
      await check.click()
      await expect(row.getByText("Live", { exact: true })).toBeVisible()

      // The same address, seen from its domain.
      await page.goto("/domains")
      await page.getByRole("link", { name: "oldshop.example" }).click()
      await page.getByRole("navigation", { name: "Domain" }).getByRole("link", { name: "Web" }).click()
      await expect(page.getByRole("link", { name: "Opens web in Harbor Cafe" })).toBeVisible()

      await page.getByRole("button", { name: "Delete menu.oldshop.example" }).click()
      const question = page.getByRole("alertdialog")
      await question.getByRole("textbox").fill("oldshop.example")
      await expect(question.getByRole("button", { name: "Delete" })).toBeDisabled()
      await expectGood(page)
      await question.getByRole("textbox").fill("menu.oldshop.example")
      await question.getByRole("button", { name: "Delete" }).click()
      await expect(page.getByRole("list", { name: "Addresses" }).getByText("menu.oldshop.example")).toHaveCount(0)
      await page.reload()
      await expect(page.getByRole("list", { name: "Addresses" }).getByText("oldshop.example", { exact: true }).first()).toBeVisible()
      await expect(page.getByText("menu.oldshop.example")).toHaveCount(0)
    })

    test("adds a DNS record, keeps the form after a refusal, and deletes it", async ({ page }) => {
      await page.goto("/domains/harborcafe.example/dns")
      await page.getByRole("button", { name: "Add record" }).click()
      const form = page.getByRole("form", { name: "New record" })
      await form.getByLabel("Name").fill("shop")
      await form.getByLabel("IPv4 address").fill("not an address")
      await form.getByRole("button", { name: "Add record" }).click()
      await expect(form.getByRole("alert")).toHaveText("Content for A record must be a valid IPv4 address.")
      await expectGood(page)
      await form.getByLabel("IPv4 address").fill("192.0.2.44")
      await form.getByRole("button", { name: "Add record" }).click()
      const row = page.getByRole("list", { name: "DNS records" }).getByRole("listitem").filter({ hasText: "192.0.2.44" })
      await expect(row).toContainText("shop.harborcafe.example")
      await row.getByRole("button", { name: "Delete" }).click()
      await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click()
      await expect(row).toHaveCount(0)
      await page.reload()
      await expect(page.getByText("8 records")).toBeVisible()
    })

    test("takes the records away as a file, and reads one", async ({ page }) => {
      await page.goto("/domains/harborcafe.example/dns")
      await page.getByRole("button", { name: "Zone file" }).click()
      await expectGood(page)
      const file = page.getByRole("region", { name: "Zone file" })
      const [download] = await Promise.all([page.waitForEvent("download"), file.getByRole("button", { name: "Download" }).click()])
      expect(download.suggestedFilename()).toBe("harborcafe.example.txt")
      const chunks: Buffer[] = []
      for await (const chunk of await download.createReadStream()) chunks.push(chunk as Buffer)
      expect(Buffer.concat(chunks).toString()).toContain("_dmarc.harborcafe.example.")
      await file.getByLabel("Add records from a file").setInputFiles({
        name: "zone.txt", mimeType: "text/plain", buffer: Buffer.from("; old\nblog.harborcafe.example. 300 IN A 192.0.2.60\n"),
      })
      await file.getByRole("button", { name: "Add 1 record" }).click()
      await expect(page.getByText("9 records")).toBeVisible()
    })
  })
}

test("adds a domain from anywhere", async ({ page }) => {
  await page.goto("/projects/atlas-docs/overview")
  await page.getByRole("button", { name: "+ New" }).click()
  await page.getByRole("menuitem", { name: /^Domain/ }).click()
  await expect(page.getByLabel("Project it opens")).toHaveValue("atlas-docs")
  await page.getByLabel("App").selectOption("api")
  await page.getByLabel("Domain", { exact: true }).fill("api.atlas.example")
  await page.getByRole("button", { name: "Add domain" }).click()
  await expect(page.getByRole("group", { name: "TXT record for api.atlas.example" })).toBeVisible()
  await page.getByRole("link", { name: "Go to the domains of Atlas Docs" }).click()
  await expect(page.getByRole("list", { name: "Domains" })).toContainText("api.atlas.example")
})
