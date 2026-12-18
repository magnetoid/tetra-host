import { execFileSync } from "node:child_process"
import path from "node:path"

import type { Page } from "@playwright/test"

import { expect, signIn, test, type Team } from "./start"

const PYTHON = process.env.TETRA_PYTHON || path.join(__dirname, "../../../.venv/bin/python")

/**
 * The team proved this address is theirs. Proof needs a TXT record in real DNS, which a test
 * can't make, so the proven address goes straight into the panel's database.
 */
function proveAddress(team: Team, hostname: string) {
  execFileSync(PYTHON, ["-I", "-c", `
import sqlite3, sys, uuid
from datetime import UTC, datetime
db = sqlite3.connect(sys.argv[1])
(tenant,) = db.execute("select id from tenants where slug = ?", (sys.argv[2],)).fetchone()
now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
db.execute(
    "insert into domains (id, tenant_id, project, hostname, status, token, cf_hostname_id, created_at, updated_at)"
    " values (?, ?, '', ?, 'verified', '', '', ?, ?)",
    (str(uuid.uuid4()), tenant, sys.argv[3], now, now),
)
db.commit()
`, path.join(process.env.TETRA_TEST_FOLDER!, "test.db"), team.slug, hostname])
}

/** Through the console's own proxy, as the person signed in. */
const send = (page: Page, path: string, method = "GET", body?: object) =>
  page.evaluate(
    async ([p, m, b]) => {
      const answer = await fetch(`/api/proxy${p}`, {
        method: m, headers: b ? { "Content-Type": "application/json" } : {}, body: b ? JSON.stringify(b) : undefined,
      })
      return { status: answer.status, body: (await answer.json()) as unknown }
    },
    [path, method, body] as const,
  )
const mailboxes = (page: Page) => page.getByRole("list", { name: "Mailboxes" })
const toggle = (page: Page, name: string) => page.getByRole("switch", { name, exact: true })
const NOT_HERE = "This page isn't available. Its plugin may be switched off."

test("mail on the team's own domain: set up, a mailbox, the plan's limit, and gone", async ({ page, team }) => {
  const domain = `shop-${Date.now()}.example`
  proveAddress(team, domain)
  await page.goto(`/domains/${domain}/mail`)
  await signIn(page, team.owner)
  await page.getByRole("button", { name: "Set up mail" }).click()
  // A new team is on the free plan.
  await expect(page.getByText("0 of 1 mailboxes, 0 of 1 GB given to mailboxes")).toBeVisible()
  await expect(page.getByRole("list", { name: "DNS for mail" }).getByRole("listitem")).toHaveCount(4)
  await expect(page.getByRole("link", { name: "Open webmail" })).toHaveAttribute("href", "https://webmail.mail.example")

  await page.getByRole("button", { name: "Add mailbox" }).click()
  const form = page.getByRole("form", { name: "New mailbox" })
  await form.getByLabel("Address").fill("ann")
  await form.getByRole("button", { name: "Add mailbox" }).click()
  const shown = page.getByRole("alertdialog", { name: `The password of ann@${domain}` })
  await expect(shown.getByText("It isn't shown again", { exact: false })).toBeVisible()
  await shown.getByRole("button", { name: "Done" }).click()
  await expect(mailboxes(page).getByRole("listitem", { name: `ann@${domain}` })).toBeVisible()
  await expect(page.getByText("1 of 1 mailboxes, 1 of 1 GB given to mailboxes")).toBeVisible()

  // The backend refuses what goes past the plan.
  await page.getByRole("button", { name: `Change ann@${domain}` }).click()
  await page.getByRole("menuitem", { name: "Change size" }).click()
  const size = page.getByRole("alertdialog", { name: `Size of ann@${domain}` })
  await size.getByLabel("Size in GB").fill("2")
  await size.getByRole("button", { name: "Save" }).click()
  await expect(size.getByRole("alert")).toHaveText(
    "Your plan allows 1 GB of mail and 1 GB is given to mailboxes. Choose a smaller size, or ask for a larger plan.",
  )
  await size.getByRole("button", { name: "Cancel" }).click()
  expect(await send(page, "/mail/mailboxes", "POST", { local_part: "bob", domain, quota_mb: 1, password: "" })).toMatchObject({
    status: 402, body: { detail: "Your plan allows 1 mailboxes and you have 1. Remove one, or ask for a larger plan." },
  })

  await page.getByRole("button", { name: `Change ann@${domain}` }).click()
  await page.getByRole("menuitem", { name: "Delete" }).click()
  const question = page.getByRole("alertdialog", { name: `Delete ann@${domain}?` })
  await question.getByLabel("Type the address to delete it").fill(`ann@${domain}`)
  await question.getByRole("button", { name: "Delete" }).click()
  await expect(page.getByText("No mailboxes yet.")).toBeVisible()
  await page.reload()
  await expect(page.getByText("0 of 1 mailboxes, 0 of 1 GB given to mailboxes")).toBeVisible()
})

test("refused on a domain the team doesn't have, without saying whose it is", async ({ page, team }) => {
  await page.goto("/domains")
  await signIn(page, team.owner)
  await expect(page).toHaveURL("/domains")
  const NOT_YOURS = "Add this domain under Domains first."
  const nobodys = `nobody-${Date.now()}.example`
  expect(await send(page, `/mail/domains/${nobodys}/setup`)).toEqual({ status: 200, body: { allowed: false, reason: NOT_YOURS } })
  expect(await send(page, "/mail/domains", "POST", { domain: nobodys })).toMatchObject({ status: 403, body: { detail: NOT_YOURS } })
  // Another team's domain with mail on it is refused in the same words.
  const theirs = `theirs-${Date.now()}.example`
  execFileSync(PYTHON, ["-I", "-c", `
import json, sys, urllib.request
request = urllib.request.Request("http://127.0.0.1:8098/api/v1/add/domain", method="POST",
    data=json.dumps({"domain": sys.argv[1], "quota": "1", "mailboxes": "1", "aliases": "1"}).encode(),
    headers={"X-API-Key": sys.argv[2], "Content-Type": "application/json"})
urllib.request.urlopen(request).read()
`, theirs, process.env.TETRA_FAKE_MAILCOW_KEY!])
  expect(await send(page, "/mail/domains", "POST", { domain: theirs })).toMatchObject({ status: 403, body: { detail: NOT_YOURS } })
})

test("switching Domains off takes Mail and its + New away, and on brings them back", async ({ page, team }) => {
  const domain = `cafe-${Date.now()}.example`
  proveAddress(team, domain)
  await page.goto(`/domains/${domain}/mail`)
  await signIn(page, team.owner)
  await expect(page.getByRole("button", { name: "Set up mail" })).toBeVisible()
  await page.goto("/new/mailbox")
  await expect(page.getByText("Set up mail on a domain first.")).toBeVisible()

  await page.goto("/settings/plugins")
  await toggle(page, "Domains").click()
  await page.getByRole("alertdialog", { name: "Mail needs Domains. Switch off both?" })
    .getByRole("button", { name: "Switch off both" }).click()
  await expect(toggle(page, "Mail")).not.toBeChecked()
  await page.reload()
  await expect(toggle(page, "Domains")).not.toBeChecked()
  await page.goto(`/domains/${domain}/mail`)
  await expect(page.getByRole("heading", { name: NOT_HERE })).toBeVisible()
  await page.goto("/new/mailbox")
  await expect(page.getByRole("heading", { name: NOT_HERE })).toBeVisible()
  expect((await send(page, "/mail/usage")).status).toBe(404)

  await page.goto("/settings/plugins")
  await toggle(page, "Mail").click()
  await page.getByRole("alertdialog", { name: "Mail needs Domains. Switch on both?" })
    .getByRole("button", { name: "Switch on both" }).click()
  await expect(toggle(page, "Domains")).toBeChecked()
  await expect(toggle(page, "Mail")).toBeChecked()
  await page.reload()
  await expect(toggle(page, "Mail")).toBeChecked()
  await page.goto(`/domains/${domain}/mail`)
  await expect(page.getByRole("button", { name: "Set up mail" })).toBeVisible()
  await page.goto("/new/mailbox")
  await expect(page.getByText("Set up mail on a domain first.")).toBeVisible()
})
