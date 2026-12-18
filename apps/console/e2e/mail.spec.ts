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

const mailboxes = (page: Page) => page.getByRole("list", { name: "Mailboxes" })
const records = (page: Page) => page.getByRole("list", { name: "DNS for mail" })

for (const [kind, width, theme] of [["a desk", 1280, "light"], ["a phone in the dark", 375, "dark"]] as const) {
  test.describe(`on ${kind}`, () => {
    test.use({ viewport: { width, height: 800 }, contextOptions: { reducedMotion: "reduce" } })
    test.beforeEach(async ({ context, baseURL }) => {
      await context.addCookies([{ name: "tetra-theme", value: theme, url: baseURL! }])
    })

    test("adds a mailbox and an alias, adds the missing records, and deletes the mailbox", async ({ page }) => {
      await page.goto("/domains/harborcafe.example")
      await page.getByRole("navigation", { name: "Domain" }).getByRole("link", { name: "Mail" }).click()
      await expect(page.getByText("4 of 25 mailboxes, 12 of 25 GB given to mailboxes")).toBeVisible()
      await expect(records(page).getByRole("listitem").filter({ hasText: "dkim._domainkey.harborcafe.example" })).toHaveAttribute("data-state", "missing")
      await expectGood(page)

      // A mailbox, with a password the panel makes and shows once.
      await page.getByRole("button", { name: "Add mailbox" }).click()
      const form = page.getByRole("form", { name: "New mailbox" })
      await form.getByLabel("Address").fill("bob")
      await expect(form.getByLabel("Make one for me, shown once")).toBeChecked()
      await expectGood(page)
      await form.getByRole("button", { name: "Add mailbox" }).click()
      const shown = page.getByRole("alertdialog", { name: "The password of bob@harborcafe.example" })
      await expect(shown.getByText(/^smpl-/)).toBeVisible()
      await expect(shown.getByText("It isn't shown again", { exact: false })).toBeVisible()
      await expectGood(page)
      await shown.getByRole("button", { name: "Done" }).click()
      await expect(page.getByText(/smpl-/)).toHaveCount(0)
      await expect(mailboxes(page).getByRole("listitem", { name: "bob@harborcafe.example" })).toBeVisible()

      // Past what the plan has left.
      await page.getByRole("button", { name: "Change bob@harborcafe.example" }).click()
      await page.getByRole("menuitem", { name: "Change size" }).click()
      const size = page.getByRole("alertdialog", { name: "Size of bob@harborcafe.example" })
      await size.getByLabel("Size in GB").fill("20")
      await size.getByRole("button", { name: "Save" }).click()
      await expect(size.getByRole("alert")).toContainText("Your plan allows 25 GB of mail")
      await size.getByRole("button", { name: "Cancel" }).click()

      // An alias that goes to it.
      await page.getByRole("button", { name: "Add alias" }).click()
      const alias = page.getByRole("form", { name: "New alias" })
      await alias.getByLabel("Alias").fill("menu")
      await alias.getByLabel("Goes to").fill("bob@harborcafe.example")
      await alias.getByRole("button", { name: "Add alias" }).click()
      await expect(page.getByRole("list", { name: "Aliases" }).getByText("menu@harborcafe.example")).toBeVisible()

      // The DKIM record was missing, and its zone is kept here.
      await page.getByRole("button", { name: "Add missing records" }).click()
      await expect(records(page).getByRole("listitem").filter({ hasText: "dkim._domainkey.harborcafe.example" })).toHaveAttribute("data-state", "ok")
      await expect(page.getByRole("button", { name: "Add missing records" })).toHaveCount(0)

      // Deleted only once its address is typed.
      await page.getByRole("button", { name: "Change bob@harborcafe.example" }).click()
      await page.getByRole("menuitem", { name: "Delete" }).click()
      const question = page.getByRole("alertdialog", { name: "Delete bob@harborcafe.example?" })
      await question.getByLabel("Type the address to delete it").fill("bob")
      await expect(question.getByRole("button", { name: "Delete" })).toBeDisabled()
      await expectGood(page)
      await question.getByLabel("Type the address to delete it").fill("bob@harborcafe.example")
      await question.getByRole("button", { name: "Delete" }).click()
      await expect(mailboxes(page).getByRole("listitem", { name: "bob@harborcafe.example" })).toHaveCount(0)
    })

    test("releases a held message, and adds a mailbox from + New", async ({ page }) => {
      await page.goto("/domains/northlight.example/mail")
      await expect(records(page).getByRole("listitem")).toHaveCount(4)
      await expect(page.getByRole("button", { name: "Add missing records" })).toHaveCount(0)
      const held = page.getByRole("list", { name: "Held messages" })
      await expect(held.getByRole("listitem")).toHaveCount(2)
      await page.getByRole("button", { name: "Release Your invoice is overdue to ops@northlight.example" }).click()
      const question = page.getByRole("alertdialog", { name: "Let ops@northlight.example have this message?" })
      await expectGood(page)
      await question.getByRole("button", { name: "Release" }).click()
      await expect(held.getByRole("listitem")).toHaveCount(1)

      await page.goto("/new/mailbox?domain=northlight.example")
      const form = page.getByRole("form", { name: "New mailbox" })
      await expect(form.getByLabel("Domain")).toHaveValue("northlight.example")
      await form.getByLabel("Address").fill("desk")
      await form.getByLabel("Type one").check()
      await form.getByLabel("Password").fill("a-typed-password")
      await expectGood(page)
      await form.getByRole("button", { name: "Add mailbox" }).click()
      await expect(page).toHaveURL(/\/domains\/northlight\.example\/mail$/)
      await expect(mailboxes(page).getByRole("listitem", { name: "desk@northlight.example" })).toBeVisible()
    })
  })
}
