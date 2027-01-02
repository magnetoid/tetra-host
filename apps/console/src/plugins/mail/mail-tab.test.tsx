import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { DomainEntry } from "@/contract/domains"
import type { MailDomainDetail, MailSetup } from "@/contract/mail"
import type { Capabilities, Role } from "@/contract/plugins"
import type { ApiInit } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { MailTab } from "./mail-tab"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
const who = vi.hoisted(() => ({ person: {} as Partial<Capabilities["person"]> }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))
vi.mock("@/lib/capabilities", async (original) => ({ ...(await original<object>()), getCapabilities: async () => ({ person: who.person }) }))
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const GB = 1024 ** 3
const SILENT = "Mail can't be reached right now."
const FULL = "Your plan allows 25 mailboxes and you have 25. Remove one, or ask for a larger plan."

let detail: MailDomainDetail
let setup: MailSetup
/** Answers to single calls, by their start: a body, or an error to throw. */
let instead: Record<string, unknown>
beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {})
  router.refresh.mockReset()
  instead = {}
  setup = { allowed: true, reason: "" }
  detail = {
    domain: "acme.example",
    active: true,
    mailboxes: [
      { username: "ann@acme.example", name: "Ann", domain: "acme.example", quota_bytes: GB, quota_used_bytes: GB / 2, percent_used: 50, messages: 12, active: true },
      { username: "full@acme.example", name: "", domain: "acme.example", quota_bytes: GB, quota_used_bytes: GB * 0.95, percent_used: 95, messages: 900, active: true },
    ],
    aliases: [{ id: 3, address: "sales@acme.example", goto: "ann@acme.example", domain: "acme.example", active: true }],
    records: [
      { type: "MX", name: "acme.example", wanted: "mail.platform.example", found: ["mail.platform.example"], state: "ok", unknown: false },
      { type: "TXT", name: "acme.example", wanted: "v=spf1 mx ~all", found: ["v=spf1 -all"], state: "different", unknown: false },
      { type: "TXT", name: "dkim._domainkey.acme.example", wanted: "v=DKIM1;k=rsa;p=KEY", found: [], state: "missing", unknown: false },
      { type: "TXT", name: "_dmarc.acme.example", wanted: "v=DMARC1; p=quarantine", found: [], state: "missing", unknown: true },
    ],
    usage: { mailboxes_used: 4, mailboxes_limit: 25, storage_mb_used: 12288, storage_mb_limit: 25600, unlimited: false },
    webmail_url: "https://webmail.platform.example",
    client_settings: { imap_host: "mail.platform.example", imap_port: 993, smtp_host: "mail.platform.example", smtp_ports: [465, 587] },
    last_backup_at: null,
  }
  api.mockReset()
  api.mockImplementation(async (path: string, init: ApiInit = {}) => {
    const call = `${init.method ?? "GET"} ${path}`
    if (/^GET \/mail\/domains\/[^/]+\/backups$/.test(call)) return { ready: true, has_storage: true, last_at: null, deleted: [] }
    const key = Object.keys(instead).find((start) => call.startsWith(start))
    if (key) {
      if (instead[key] instanceof Error) throw instead[key]
      return instead[key]
    }
    if (call === "GET /mail/domains/acme.example") return structuredClone(detail)
    if (call === "GET /mail/domains/acme.example/setup") return setup
    if (call.startsWith("GET /mail/quarantine")) return [{ id: 7, subject: "Win a prize", sender: "x@spam.example", rcpt: "ann@acme.example", score: 9.5, created: 0 }]
    if (call === "GET /mail/mailboxes/ann%40acme.example/app-passwords") return [{ id: 1, name: "phone", active: true }]
    if (init.method === "PATCH" || call === "POST /mail/mailboxes") return { message: "Done.", username: "x", password: "" }
    return { ok: true, message: "Done." }
  })
})

const entry = (more: Partial<DomainEntry> = {}): DomainEntry => ({
  name: "acme.example", zone: null, mail: [{ domain_name: "acme.example", mailboxes: 2, aliases: 1, active: true }], hostnames: [], ...more,
})
const open = async (domain = entry(), role: Role = "owner", silent: string[] = [], more: Partial<Capabilities["person"]> = {}) => {
  who.person = { role, reach: "all", looks_after_mail: false, ...more }
  return renderServer(<>{await MailTab({ domain, silent, role, searchParams: {} })}<Toaster /></>)
}
const changes = () => api.mock.calls.filter(([, init]) => init?.method).map(([path, init]) => [init.method, path, init.body])
const mailboxRow = (address: string) => screen.getByRole("listitem", { name: address })
const actionsOf = async (address: string, action: string) => {
  await userEvent.click(within(mailboxRow(address)).getByRole("button", { name: `Change ${address}` }))
  await userEvent.click(await screen.findByRole("menuitem", { name: action }))
}

it("shows what the plan allows and what is used", async () => {
  await open()
  expect(screen.getByText("4 of 25 mailboxes, 12 of 25 GB given to mailboxes")).toBeInTheDocument()
  expect(screen.getByRole("meter", { name: "Mail storage given to mailboxes" })).toHaveAttribute("aria-valuenow", "48")
})

it("shows a nearly full mailbox in red", async () => {
  await open()
  expect(within(mailboxRow("full@acme.example")).getByRole("meter")).toHaveAttribute("data-full")
  expect(within(mailboxRow("ann@acme.example")).getByRole("meter")).not.toHaveAttribute("data-full")
  expect(within(mailboxRow("ann@acme.example")).getByText("512 MB of 1.0 GB")).toBeInTheDocument()
})

it("asks for the address before deleting a mailbox", async () => {
  await open()
  await actionsOf("full@acme.example", "Delete")
  const dialog = await screen.findByRole("alertdialog", { name: "Delete full@acme.example?" })
  expect(dialog).toHaveTextContent("Its messages are deleted with it, 900 now. This can't be undone.")
  const remove = within(dialog).getByRole("button", { name: "Delete" })
  expect(remove).toBeDisabled()
  await userEvent.type(within(dialog).getByRole("textbox", { name: "Type the address to delete it" }), "full@acme.example")
  await userEvent.click(remove)
  await waitFor(() => expect(changes()).toEqual([["DELETE", "/mail/mailboxes/full%40acme.example", undefined]]))
})

it("shows a password the panel made once, and not after closing", async () => {
  instead["PATCH /mail/mailboxes/ann%40acme.example"] = { message: "Done.", username: "ann@acme.example", password: "abcd-efgh-jkmn-pqrs-tuvw" }
  await open()
  await actionsOf("ann@acme.example", "New password")
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Set the new password" }))
  const shown = await screen.findByRole("alertdialog", { name: "The new password of ann@acme.example" })
  expect(shown).toHaveTextContent("abcd-efgh-jkmn-pqrs-tuvw")
  expect(shown).toHaveTextContent("It isn't shown again")
  expect(changes()).toEqual([["PATCH", "/mail/mailboxes/ann%40acme.example", { password: "" }]])
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  await waitFor(() => expect(screen.queryByText("abcd-efgh-jkmn-pqrs-tuvw")).not.toBeInTheDocument())
})

it("says what the plan allows when a mailbox doesn't fit", async () => {
  instead["POST /mail/mailboxes"] = new ApiError(402, { detail: FULL })
  await open()
  await userEvent.click(screen.getByRole("button", { name: "Add mailbox" }))
  const form = screen.getByRole("form", { name: "New mailbox" })
  await userEvent.type(within(form).getByRole("textbox", { name: "Address" }), "bob")
  await userEvent.click(within(form).getByRole("button", { name: "Add mailbox" }))
  expect(await within(form).findByRole("alert")).toHaveTextContent(FULL)
  expect(changes()[0]).toEqual(["POST", "/mail/mailboxes", { local_part: "bob", domain: "acme.example", name: "", quota_mb: 3072, password: "" }])
})

it("offers a smaller size when less than 3 GB is left", async () => {
  detail.usage!.storage_mb_used = 24576
  await open()
  await userEvent.click(screen.getByRole("button", { name: "Add mailbox" }))
  expect(screen.getByRole("spinbutton", { name: "Size in GB" })).toHaveValue(1)
})

it("promises the records only to somebody who can add them", async () => {
  await open(entry({ zone: { id: "z1", status: "active", paused: false } }), "member")
  expect(screen.getByText("This domain's DNS is kept here. An owner or admin can add missing records.")).toBeInTheDocument()
  expect(screen.queryByText(/can be added for you/)).not.toBeInTheDocument()
})

it("shows each record's state, and adds missing ones only where the DNS is kept here", async () => {
  const { unmount } = await open(entry({ zone: { id: "z1", status: "active", paused: false } }))
  const records = screen.getByRole("list", { name: "DNS for mail" })
  expect(within(records).getAllByRole("listitem").map((li) => li.getAttribute("data-state"))).toEqual(["ok", "different", "missing", "unknown"])
  // It may well be there, so it isn't said the way a missing one is.
  expect(within(records).getByText("Couldn't be checked")).toHaveClass("text-status-warn")
  expect(within(records).getByText("Missing")).toHaveClass("text-status-err")
  await userEvent.click(screen.getByRole("button", { name: "Add missing records" }))
  await waitFor(() => expect(changes()).toEqual([["POST", "/mail/domains/acme.example/records", undefined]]))
  unmount()

  await open()
  expect(screen.queryByRole("button", { name: "Add missing records" })).not.toBeInTheDocument()
  expect(screen.getByText(/Add these records where you keep the DNS of acme\.example/)).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Copy value of the TXT record dkim._domainkey.acme.example" })).toBeInTheDocument()
})

it("lets members look without changing anything", async () => {
  await open(entry(), "member")
  expect(screen.getByRole("list", { name: "Mailboxes" })).toBeInTheDocument()
  for (const name of ["Add mailbox", "Add alias", "Stop mail for this domain", "Release", "Change ann@acme.example"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  }
  expect(screen.getByRole("link", { name: "Open webmail" })).toHaveAttribute("href", "https://webmail.platform.example")
})

it("lets members whom an owner gave the mail change it, but not stop it", async () => {
  await open(entry(), "member", [], { looks_after_mail: true })
  expect(screen.getByRole("button", { name: "Add mailbox" })).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Change ann@acme.example" })).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Stop mail for this domain" })).not.toBeInTheDocument()
})

it("says nothing of the plan to somebody who was given only some projects", async () => {
  detail.usage = null
  await open(entry(), "member", [], { reach: "chosen", looks_after_mail: false })
  expect(screen.queryByText(/given to mailboxes/)).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Add mailbox" }))
  expect(screen.getByRole("spinbutton", { name: "Size in GB" })).toHaveValue(3)
})

it("offers to set up mail only on the team's own domain", async () => {
  const none = entry({ mail: [] })
  const { unmount } = await open(none)
  expect(screen.getByText(/adds the MX, SPF, DKIM and DMARC records/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Set up mail" }))
  await waitFor(() => expect(changes()).toEqual([["POST", "/mail/domains", { domain: "acme.example" }]]))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  unmount()

  setup = { allowed: false, reason: "Add this domain under Domains first." }
  const second = await open(none)
  expect(screen.getByText("Add this domain under Domains first.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Set up mail" })).not.toBeInTheDocument()
  second.unmount()

  setup = { allowed: true, reason: "" }
  await open(none, "member")
  expect(screen.queryByRole("button", { name: "Set up mail" })).not.toBeInTheDocument()
  expect(screen.getByText("Owners and admins of the team can set up mail here.")).toBeInTheDocument()
})

it("says so when Mailcow doesn't answer", async () => {
  instead["GET /mail/domains/acme.example"] = new ApiError(503, { detail: SILENT })
  const { unmount } = await open()
  expect(screen.getByText(SILENT, { exact: false })).toBeInTheDocument()
  unmount()
  await open(entry({ mail: [] }), "owner", ["Mailcow"])
  expect(screen.getByText(SILENT, { exact: false })).toBeInTheDocument()
})

it("shows the mail of a subdomain on its zone's page, and offers the zone's own", async () => {
  const shop = { ...detail, domain: "shop.acme.example", mailboxes: [{ ...detail.mailboxes[0], username: "ann@shop.acme.example", domain: "shop.acme.example" }] }
  instead["GET /mail/domains/shop.acme.example"] = shop
  const page = entry({ mail: [{ domain_name: "shop.acme.example", mailboxes: 1, aliases: 0, active: true }] })
  const { unmount } = await renderServer(<>{await MailTab({ domain: page, silent: [], role: "owner", searchParams: {} })}</>)
  expect(screen.getByRole("listitem", { name: "ann@shop.acme.example" })).toBeInTheDocument()
  const choice = screen.getByRole("navigation", { name: "Mail domains" })
  expect(within(choice).getByRole("link", { name: "shop.acme.example" })).toHaveAttribute("aria-current", "page")
  expect(within(choice).getByRole("link", { name: "acme.example" })).toHaveAttribute("href", "/domains/acme.example/mail?mail=acme.example")
  unmount()

  await renderServer(<>{await MailTab({ domain: page, silent: [], role: "owner", searchParams: { mail: "acme.example" } })}</>)
  expect(screen.getByRole("button", { name: "Set up mail" })).toBeInTheDocument()
  expect(api.mock.calls.map(([path]) => path)).toContain("/mail/domains/acme.example/setup")
})
