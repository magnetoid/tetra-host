import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { DnsAnswer, DnsRecord } from "@/contract/domains"
import { ApiError } from "@/lib/errors"
import { dnsRecord } from "@/test/domains"

import { Records } from "./records"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

/** What Cloudflare has, and what it answers to a change. */
let held: DnsRecord[]
let refusal: string | null
let readable: boolean
beforeEach(() => {
  held = []
  refusal = null
  readable = true
  api.mockReset()
  api.mockImplementation(async (path: string, init?: { method?: string }) => {
    if (!init?.method) {
      return {
        providers: [{ name: "Cloudflare", status: readable ? "connected" : "degraded", detail: "" }],
        selected_zone: "z", zones: [], records: readable ? held : [],
      } satisfies DnsAnswer
    }
    if (refusal) throw new ApiError(400, { detail: refusal })
    return { ok: true, message: "Imported 2 records." }
  })
})

const show = (records: DnsRecord[] | null, canChange = true) =>
  render(<><Records zone="z" domain="acme.example" initial={records} canChange={canChange} /><Toaster /></>)
const rows = () => within(screen.getByRole("list", { name: "DNS records" })).getAllByRole("listitem")
const changes = () => api.mock.calls.filter(([, init]) => init?.method).map(([path, init]) => [init.method, path, init.body])

it("finds records by name, content and type", async () => {
  show([
    dnsRecord({ id: "1", name: "www.acme.example" }),
    dnsRecord({ id: "2", name: "acme.example", proxied: true }),
    dnsRecord({ id: "3", name: "acme.example", type: "MX", content: "mail.other.example", proxied: null, priority: 10 }),
  ])
  expect(rows().map((r) => r.textContent!.replace("EditDelete", ""))).toEqual([
    "Aacme.example192.0.2.1Through Cloudflare", "MXacme.examplemail.other.examplePriority 10", "Awww.acme.example192.0.2.1",
  ])
  await userEvent.type(screen.getByRole("searchbox", { name: "Find a record" }), "Other")
  expect(rows()).toHaveLength(1)
  expect(screen.getByText("1 of 3 records")).toBeInTheDocument()
  await userEvent.clear(screen.getByRole("searchbox"))
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Type" }), "A")
  expect(rows()).toHaveLength(2)
  await userEvent.type(screen.getByRole("searchbox"), "nothing")
  expect(screen.getByText("No record matches that.")).toBeInTheDocument()
})

it("shows all of 250", () => {
  const { container } = show(Array.from({ length: 250 }, (_, i) => dnsRecord({ id: `${i}`, name: `h${i}.acme.example` })))
  // Asking for the role of each takes ten seconds here.
  expect(container.querySelectorAll("li")).toHaveLength(250)
  expect(screen.getByText("250 records")).toBeInTheDocument()
})

it("adds one with the keyboard only", async () => {
  const user = userEvent.setup()
  show([])
  screen.getByRole("button", { name: "Add record" }).focus()
  await user.keyboard("{Enter}")
  expect(screen.getByLabelText("Type")).toHaveFocus()
  await user.tab()
  await user.keyboard("www")
  expect(screen.getByText(/This record is for www\.acme\.example\./)).toBeInTheDocument()
  await user.tab()
  await user.keyboard("192.0.2.9")
  await user.tab()
  await user.keyboard(" ")
  held = [dnsRecord({ content: "192.0.2.9", proxied: true })]
  await user.tab()
  await user.keyboard("{Enter}")
  await waitFor(() => expect(rows()).toHaveLength(1))
  expect(changes()).toEqual([["POST", "/dns/zones/z/records", {
    type: "A", name: "www.acme.example", content: "192.0.2.9", ttl: 1, proxied: true, priority: null,
  }]])
  expect(api).toHaveBeenLastCalledWith("/dns?zone=z&refresh=1")
  expect(screen.queryByRole("form")).not.toBeInTheDocument()
})

it("asks for a priority and for Cloudflare only where they mean something", async () => {
  show([])
  await userEvent.click(screen.getByRole("button", { name: "Add record" }))
  const kinds: Record<string, [boolean, boolean]> = {}
  for (const option of within(screen.getByLabelText("Type")).getAllByRole("option")) {
    await userEvent.selectOptions(screen.getByLabelText("Type"), option)
    kinds[option.textContent!] = [!!screen.queryByLabelText("Priority"), !!screen.queryByRole("switch")]
  }
  expect(kinds).toEqual({
    A: [false, true], AAAA: [false, true], CNAME: [false, true], MX: [true, false], TXT: [false, false],
    NS: [false, false], SRV: [true, false], CAA: [false, false],
  })
})

it("doesn't send a setting that was chosen for another type", async () => {
  show([])
  await userEvent.click(screen.getByRole("button", { name: "Add record" }))
  await userEvent.click(screen.getByRole("switch"))
  await userEvent.selectOptions(screen.getByLabelText("Type"), "MX")
  const form = within(screen.getByRole("form", { name: "New record" }))
  await userEvent.click(form.getByRole("button", { name: "Add record" }))
  expect(form.getByRole("alert")).toHaveTextContent("mail.example.com")
  await userEvent.type(form.getByLabelText("Mail server"), "mail.acme.example")
  await userEvent.clear(form.getByLabelText("Priority"))
  await userEvent.type(form.getByLabelText("Priority"), "70000")
  await userEvent.click(form.getByRole("button", { name: "Add record" }))
  expect(form.getByRole("alert")).toHaveTextContent("0 to 65535")
  expect(api).not.toHaveBeenCalled()
  await userEvent.clear(form.getByLabelText("Priority"))
  await userEvent.type(form.getByLabelText("Priority"), "5")
  await userEvent.click(form.getByRole("button", { name: "Add record" }))
  await waitFor(() => expect(changes()).toHaveLength(1))
  expect(changes()[0][2]).toEqual({ type: "MX", name: "acme.example", content: "mail.acme.example", ttl: 1, priority: 5, proxied: false })
})

it("changes one and keeps its lifetime", async () => {
  show([dnsRecord()])
  await userEvent.click(screen.getByRole("button", { name: "Edit A www.acme.example" }))
  const box = screen.getByLabelText("IPv4 address")
  await userEvent.clear(box)
  await userEvent.type(box, "192.0.2.2{Enter}")
  await waitFor(() => expect(changes()).toEqual([["PUT", "/dns/zones/z/records/r1", {
    type: "A", name: "www.acme.example", content: "192.0.2.2", ttl: 300, proxied: false, priority: null,
    was: { type: "A", name: "www.acme.example", content: "192.0.2.1", ttl: 300, proxied: false, priority: null },
  }]]))
})

it("shows what somebody else changed, and saves over it only when asked again", async () => {
  show([dnsRecord()])
  await userEvent.click(screen.getByRole("button", { name: "Edit A www.acme.example" }))
  await userEvent.clear(screen.getByLabelText("IPv4 address"))
  await userEvent.type(screen.getByLabelText("IPv4 address"), "192.0.2.2")
  refusal = "Somebody changed this record meanwhile. The list shows it as it is now."
  held = [dnsRecord({ content: "192.0.2.99" })]
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Somebody changed this record meanwhile.")
  await waitFor(() => expect(rows()[0]).toHaveTextContent("192.0.2.99"))
  expect(screen.getByLabelText("IPv4 address")).toHaveValue("192.0.2.2")
  refusal = null
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(changes()).toHaveLength(2))
  expect(changes()[1][2]).toMatchObject({ content: "192.0.2.2", was: { content: "192.0.2.99" } })
})

it("keeps the form and shows what is there now when a change is refused", async () => {
  show([dnsRecord(), dnsRecord({ id: "r2", name: "old.acme.example" })])
  await userEvent.click(screen.getByRole("button", { name: "Edit A old.acme.example" }))
  await userEvent.type(screen.getByLabelText("IPv4 address"), "0")
  // Somebody deleted it at Cloudflare meanwhile.
  refusal = "Record does not exist."
  held = [dnsRecord()]
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Record does not exist.")
  expect(screen.getByLabelText("IPv4 address")).toHaveValue("192.0.2.10")
  await waitFor(() => expect(rows()).toHaveLength(1))
})

it("asks before deleting", async () => {
  show([dnsRecord()])
  await userEvent.click(screen.getByRole("button", { name: "Delete A www.acme.example" }))
  const dialog = within(screen.getByRole("alertdialog", { name: "Delete the A record of www.acme.example?" }))
  expect(dialog.getByText("192.0.2.1")).toBeInTheDocument()
  await userEvent.click(dialog.getByRole("button", { name: "Delete" }))
  expect(await screen.findByText("No records yet.")).toBeInTheDocument()
  expect(changes()).toEqual([["DELETE", "/dns/zones/z/records/r1", undefined]])
})

it("doesn't hide that a change worked when the list can't be read again", async () => {
  show([dnsRecord()])
  readable = false
  await userEvent.click(screen.getByRole("button", { name: "Delete A www.acme.example" }))
  await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }))
  expect(await screen.findByText(/It's saved, but the list couldn't be read again/)).toBeInTheDocument()
})

it("offers to try again when nothing could be read", async () => {
  show(null)
  expect(screen.getByText(/The DNS records couldn't be read\./)).toBeInTheDocument()
  expect(screen.queryByText("No records yet.")).not.toBeInTheDocument()
  held = [dnsRecord()]
  await userEvent.click(screen.getByRole("button", { name: "Try again" }))
  await waitFor(() => expect(rows()).toHaveLength(1))
})

it("says how many records a file has before adding them", async () => {
  show([])
  await userEvent.click(screen.getByRole("button", { name: "Zone file" }))
  const file = within(screen.getByRole("region", { name: "Zone file" }))
  expect(file.getByRole("button", { name: "Add records" })).toBeDisabled()
  const picked = new File([], "zone.txt", { type: "text/plain" })
  // jsdom can't read files.
  picked.text = async () => "; from elsewhere\na.acme.example. 1 IN A 192.0.2.1\nb.acme.example. 1 IN A 192.0.2.1\n"
  await userEvent.upload(file.getByLabelText("Add records from a file"), picked)
  await userEvent.click(await file.findByRole("button", { name: "Add 2 records" }))
  expect(await screen.findByText("Imported 2 records.")).toBeInTheDocument()
  expect(changes()[0].slice(0, 2)).toEqual(["POST", "/dns/zones/z/import"])
})

it("lets members look and download", async () => {
  show([dnsRecord()], false)
  expect(rows()).toHaveLength(1)
  expect(screen.queryByRole("button", { name: /Add|Edit|Delete/ })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Zone file" }))
  expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument()
  expect(screen.queryByLabelText("Or paste it")).not.toBeInTheDocument()
})

it("doesn't offer to change a type it doesn't know", () => {
  show([dnsRecord({ type: "HTTPS", content: "1 . alpn=h3", proxied: null })])
  expect(screen.queryByRole("button", { name: /Edit/ })).not.toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Delete HTTPS www.acme.example" })).toBeInTheDocument()
})
