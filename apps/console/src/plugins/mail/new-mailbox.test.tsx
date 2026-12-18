import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { MailUsage } from "@/contract/mail"
import type { ApiInit } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { NewMailbox } from "./new-mailbox"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

let domains: string[]
let usage: MailUsage
beforeEach(() => {
  router.push.mockReset()
  domains = ["acme.example", "shop.example"]
  usage = { mailboxes_used: 1, mailboxes_limit: 25, storage_mb_used: 24576, storage_mb_limit: 25600, unlimited: false }
  api.mockReset()
  api.mockImplementation(async (path: string, init: ApiInit = {}) => {
    if (path === "/mail") {
      return {
        providers: [{ name: "Mailcow", status: "connected", detail: "" }],
        domains: domains.map((domain_name) => ({ domain_name, mailboxes: 1, aliases: 0, quota_bytes: 0, active: true })),
        mailboxes: [],
      }
    }
    if (path === "/mail/usage") return usage
    if (path === "/domains/overview") {
      // Mail on a subdomain is filed under the zone that holds it.
      const page = (name: string) => (name.endsWith(".acme.example") ? "acme.example" : name)
      const names = [...new Set(domains.map(page))]
      return { providers: [], domains: names.map((name) => ({ name, zone: null, hostnames: [], mail: domains.filter((d) => page(d) === name).map((domain_name) => ({ domain_name, mailboxes: 1, aliases: 0, active: true })) })) }
    }
    if (init.method === "POST") return { message: "Done.", username: "bob@acme.example", password: "abcd-efgh-jkmn-pqrs-tuvw" }
    throw new Error(`Not expected: ${path}`)
  })
})

const open = async (searchParams: Record<string, string> = {}) =>
  renderServer(<>{await NewMailbox({ searchParams })}<Toaster /></>)
const posts = () => api.mock.calls.filter(([, init]) => init?.method === "POST")

it("starts on the domain it was opened from", async () => {
  await open({ domain: "shop.example" })
  expect(screen.getByRole("combobox", { name: "Domain" })).toHaveValue("shop.example")
  expect(screen.getByText("1 of 25 mailboxes, 24 of 25 GB given to mailboxes")).toBeInTheDocument()
})

it("asks for mail on a domain first", async () => {
  domains = []
  await open()
  expect(screen.getByText("Set up mail on a domain first.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Go to Domains" })).toHaveAttribute("href", "/domains")
})

it("refuses a size above what the plan has left, before sending", async () => {
  await open()
  const form = screen.getByRole("form", { name: "New mailbox" })
  await userEvent.type(within(form).getByRole("textbox", { name: "Address" }), "bob")
  const size = within(form).getByRole("spinbutton", { name: "Size in GB" })
  expect(size).toHaveValue(1)
  await userEvent.clear(size)
  await userEvent.type(size, "2")
  await userEvent.click(within(form).getByRole("button", { name: "Add mailbox" }))
  expect(await within(form).findByRole("alert")).toHaveTextContent("Your plan has 1 GB left for mailboxes. Choose a smaller size, or ask for a larger plan.")
  expect(posts()).toHaveLength(0)
})

it("shows the password it made once, then opens the domain's mail", async () => {
  await open()
  const form = screen.getByRole("form", { name: "New mailbox" })
  await userEvent.type(within(form).getByRole("textbox", { name: "Address" }), "bob")
  await userEvent.click(within(form).getByRole("button", { name: "Add mailbox" }))
  const shown = await screen.findByRole("alertdialog", { name: "The password of bob@acme.example" })
  expect(shown).toHaveTextContent("abcd-efgh-jkmn-pqrs-tuvw")
  expect(posts()[0][1].body).toEqual({ local_part: "bob", domain: "acme.example", name: "", quota_mb: 1024, password: "" })
  expect(router.push).not.toHaveBeenCalled()
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/domains/acme.example/mail"))
  expect(screen.queryByText("abcd-efgh-jkmn-pqrs-tuvw")).not.toBeInTheDocument()
})

it("opens the page that holds the mail domain after adding to a subdomain", async () => {
  domains = ["shop.acme.example"]
  await open()
  const form = screen.getByRole("form", { name: "New mailbox" })
  await userEvent.type(within(form).getByRole("textbox", { name: "Address" }), "bob")
  await userEvent.clear(within(form).getByRole("spinbutton", { name: "Size in GB" }))
  await userEvent.type(within(form).getByRole("spinbutton", { name: "Size in GB" }), "1")
  await userEvent.click(within(form).getByRole("button", { name: "Add mailbox" }))
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Done" }))
  expect(router.push).toHaveBeenCalledWith("/domains/acme.example/mail?mail=shop.acme.example")
})
