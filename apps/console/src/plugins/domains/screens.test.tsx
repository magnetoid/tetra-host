import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import DomainPage from "@/app/(console)/domains/[name]/[tab]/page"
import MenuPage from "@/app/(console)/[menu]/page"
import NewPage from "@/app/(console)/new/[item]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Address, DomainEntry, Provider } from "@/contract/domains"
import type { Capabilities, Role } from "@/contract/plugins"
import type { ApiInit } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { handle } from "@/sample/backend"
import { addHardCase } from "@/sample/hard-case"
import { createStore, type Store } from "@/sample/store"
import { address, waiting } from "@/test/domains"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

/** The sample backend, with single answers replaced: by a body, or by an error to throw. */
let store: Store
let instead: Record<string, unknown>
let role: Role
const calls: string[] = []
const backend = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: backend }))
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: backend }))

beforeEach(() => {
  const now = new Date("2026-12-16T12:00:00Z")
  store = createStore(now)
  instead = {}
  role = "owner"
  calls.length = 0
  vi.spyOn(console, "error").mockImplementation(() => {})
  backend.mockImplementation(async (path: string, init: ApiInit = {}) => {
    const call = `${init.method ?? "GET"} ${path}`
    calls.push(call)
    const key = Object.keys(instead).find((start) => call.startsWith(start))
    if (key) {
      if (instead[key] instanceof Error) throw instead[key]
      return instead[key]
    }
    const { status, body } = handle(store, init.method ?? "GET", path, init.body, now)
    if (status >= 400) throw new ApiError(status, body)
    if (path === "/meta/capabilities") {
      const all = body as Capabilities
      const items = Object.fromEntries(Object.entries(all.items).map(([place, list]) => [
        place, list.filter((item) => !item.roles.length || item.roles.includes(role)),
      ])) as Capabilities["items"]
      return { ...all, items, person: { ...all.person, role } }
    }
    return structuredClone(body)
  })
})
afterEach(() => vi.restoreAllMocks())

const search = (values: Record<string, string> = {}) => Promise.resolve(values)
const openMenu = async () => renderServer(await MenuPage({ params: Promise.resolve({ menu: "domains" }), searchParams: Promise.resolve({}) }))
const openDomain = async (name: string, tab: string) =>
  renderServer(await DomainPage({ params: Promise.resolve({ name, tab }), searchParams: search() }))
const openProject = async (project: string, values = {}) =>
  renderServer(<>{await TabPage({ params: Promise.resolve({ project, tab: "domains" }), searchParams: search(values) })}<Toaster /></>)
const openNew = async (values = {}) =>
  renderServer(<>{await NewPage({ params: Promise.resolve({ item: "domain" }), searchParams: search(values) })}<Toaster /></>)
const list = (name: string) => within(screen.getByRole("list", { name })).getAllByRole("listitem")
const provider = (name: string, status: Provider["status"]): Provider => ({ name, status, detail: "secret detail" })
const entry = (name: string, more: Partial<DomainEntry> = {}): DomainEntry => ({ name, zone: null, mail: [], hostnames: [], ...more })
const ROUTING = "GET /domains/routing"

// ── The list ───────────────────────────────────────────────────

it("says of each domain where its DNS is, what it opens and how much mail it has", async () => {
  await openMenu()
  expect(list("Domains").map((li) => [...li.children].map((c) => c.textContent))).toEqual([
    ["harborcafe.example", "DNS kept here", "Harbor Cafe", "1 mailbox"],
    ["northlight.example", "DNS kept here", "No project yet", "3 mailboxes"],
    ["oldshop.example", "DNS kept elsewhere", "Field Notes", ""],
  ])
  expect(screen.getByRole("link", { name: "Add a domain" })).toHaveAttribute("href", "/new/domain")
  expect(screen.queryByRole("searchbox")).not.toBeInTheDocument()
})

it("can be searched once there are many, also by an address", async () => {
  instead["GET /domains/overview"] = {
    providers: [],
    domains: [
      ...Array.from({ length: 9 }, (_, i) => entry(`d${i}.example`)),
      entry("acme.example", { hostnames: [{ id: "1", hostname: "shop.acme.example", status: "verified", stack: "shop-1", service: null }] }),
    ],
  }
  await openMenu()
  await userEvent.type(screen.getByRole("searchbox", { name: "Find a domain" }), "SHOP")
  expect(list("Domains").map((li) => li.textContent)).toEqual(["acme.exampleDNS kept elsewhereshop-1"])
  await userEvent.type(screen.getByRole("searchbox"), "xyz")
  expect(screen.getByText("No domain matches that name.")).toBeInTheDocument()
})

it("says what is missing when Cloudflare doesn't answer, and claims nothing", async () => {
  instead["GET /domains/overview"] = { providers: [provider("Cloudflare", "degraded"), provider("Mailcow", "degraded")], domains: [entry("acme.example")] }
  const { unmount } = await openMenu()
  expect(screen.getByText(/Cloudflare doesn't answer right now/)).toBeInTheDocument()
  expect(screen.getByText(/mail server doesn't answer right now/)).toBeInTheDocument()
  expect(list("Domains")[0]).toHaveTextContent("DNS not known")
  expect(document.body).not.toHaveTextContent("secret detail")
  unmount()
  instead["GET /domains/overview"] = { providers: [provider("Cloudflare", "degraded")], domains: [] }
  await openMenu()
  expect(screen.queryByText("No domains yet")).not.toBeInTheDocument()
})

it("invites to add the first one, unless the person can't", async () => {
  instead["GET /domains/overview"] = { providers: [], domains: [] }
  const { unmount } = await openMenu()
  expect(screen.getByText("No domains yet")).toBeInTheDocument()
  unmount()
  role = "member"
  await openMenu()
  expect(screen.getByText("An owner or admin of your team can add one.")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Add a domain" })).not.toBeInTheDocument()
})

it.each([
  [{ works: false, reason: "" }, true],
  [{ works: true, reason: "" }, false],
  [{ works: null, reason: "" }, false],
  [new Error("down"), false],
])("warns only when the server is known to be unreachable: %j", async (routing, warns) => {
  instead[ROUTING] = routing
  const pages = [openMenu, () => openDomain("harborcafe.example", "web"), () => openProject("harbor-cafe")]
  for (const open of pages) {
    const { unmount } = await open()
    expect(!!screen.queryByText("Visitors can't reach apps on this server right now.")).toBe(warns)
    unmount()
  }
})

it("gives platform admins the reason", async () => {
  instead[ROUTING] = { works: false, reason: "The router isn't running." }
  await openMenu()
  expect(screen.getByRole("status")).toHaveTextContent("The router isn't running.")
})

// ── DNS ────────────────────────────────────────────────────────

it("shows the records, with buttons only for owners and admins", async () => {
  const { unmount } = await openDomain("harborcafe.example", "dns")
  expect(list("DNS records")).toHaveLength(8)
  expect(screen.getByRole("button", { name: "Add record" })).toBeInTheDocument()
  unmount()
  role = "member"
  await openDomain("harborcafe.example", "dns")
  expect(list("DNS records")).toHaveLength(8)
  expect(screen.queryByRole("button", { name: /^(Add|Edit|Delete)/ })).not.toBeInTheDocument()
})

it("lists the records a domain needs when its DNS is kept elsewhere", async () => {
  await openDomain("oldshop.example", "dns")
  expect(screen.getByRole("heading", { name: "The DNS of this domain is kept elsewhere." })).toBeInTheDocument()
  expect(screen.getByRole("group", { name: "TXT record for oldshop.example" })).toBeInTheDocument()
  expect(screen.getByText(/ALIAS or ANAME/)).toBeInTheDocument()
})

it("doesn't take a silent Cloudflare for DNS kept elsewhere", async () => {
  instead["GET /domains/overview"] = { providers: [provider("Cloudflare", "degraded")], domains: [entry("acme.example")] }
  const { unmount } = await openDomain("acme.example", "dns")
  expect(screen.getByText(/Cloudflare doesn't answer right now/)).toBeInTheDocument()
  expect(screen.queryByText(/kept elsewhere/)).not.toBeInTheDocument()
  unmount()
  await openDomain("northlight.example", "dns")
  expect(screen.getByRole("heading", { name: "This domain can't be shown now, because Cloudflare doesn't answer." })).toBeInTheDocument()
})

it("says when records can't be read, and when they don't count yet", async () => {
  addHardCase(store, new Date())
  const { unmount } = await openDomain("unreadable.example", "dns")
  expect(screen.getByText(/The DNS records couldn't be read\./)).toBeInTheDocument()
  unmount()
  store.zones[0].status = "pending"
  await openDomain("harborcafe.example", "dns")
  expect(screen.getByText(/These records don't count yet\./)).toBeInTheDocument()
})

// ── Web ────────────────────────────────────────────────────────

it("shows the addresses under a domain and where they open", async () => {
  await openDomain("harborcafe.example", "web")
  expect(list("Addresses")).toHaveLength(1)
  expect(screen.getByRole("link", { name: "Opens web in Harbor Cafe" })).toHaveAttribute("href", "/projects/harbor-cafe/domains?app=web")
  expect(screen.getByText(/5,959 requests from about 94 visitors a day\. Cloudflare answered 60%/)).toBeInTheDocument()
})

it("makes sense without an address, and without a zone", async () => {
  const { unmount } = await openDomain("northlight.example", "web")
  expect(screen.getByText("No app opens at this domain yet.")).toBeInTheDocument()
  expect(calls.filter((c) => c.startsWith("GET /domains?"))).toEqual([])
  unmount()
  await openDomain("oldshop.example", "web")
  expect(list("Addresses")).toHaveLength(1)
  expect(screen.queryByRole("heading", { name: "Cloudflare" })).not.toBeInTheDocument()
})

it("changes how Cloudflare treats visitors", async () => {
  await openDomain("harborcafe.example", "web")
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Encryption" }), "All the way, certificate checked")
  await waitFor(() => expect(store.zones[0].settings.ssl).toBe("strict"))
  await waitFor(() => expect(screen.getByRole("switch", { name: "Always use HTTPS" })).toBeEnabled())
  await userEvent.click(screen.getByRole("switch", { name: "Always use HTTPS" }))
  await waitFor(() => expect(screen.getByRole("switch", { name: "Always use HTTPS" })).not.toBeChecked())
  await userEvent.click(screen.getByRole("switch", { name: "DNSSEC" }))
  expect(await screen.findByText("Waiting for the DS record where you bought the domain")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Empty the cache" }))
  await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Empty the cache" }))
  await waitFor(() => expect(calls).toContain("POST /dns/zones/z-harborcafe/purge"))
})

it("keeps a setting that was refused as it was", async () => {
  instead["PATCH /dns/zones"] = new ApiError(403, { detail: "Not allowed on this plan." })
  await renderServer(<>{await DomainPage({ params: Promise.resolve({ name: "harborcafe.example", tab: "web" }), searchParams: search() })}<Toaster /></>)
  await userEvent.click(screen.getByRole("switch", { name: "Always use HTTPS" }))
  expect(await screen.findByText("Not allowed on this plan.")).toBeInTheDocument()
  expect(screen.getByRole("switch", { name: "Always use HTTPS" })).toBeChecked()
})

it.each(["empty", "refused"])("says that settings aren't known when the answer is %s", async (how) => {
  instead["GET /dns/zones"] = how === "empty"
    ? { ssl: "", always_use_https: "", development_mode: "", security_level: "", dnssec: "", points: [], totals: { requests: 0, cached_requests: 0, threats: 0 } }
    : new ApiError(502, { detail: "Cloudflare request failed." })
  await openDomain("harborcafe.example", "web")
  const part = within(screen.getByRole("region", { name: "Cloudflare" }))
  expect(part.getAllByText("Not known")).toHaveLength(5)
  expect(part.queryByRole("switch")).not.toBeInTheDocument()
  expect(list("Addresses")).toHaveLength(1)
  expect(screen.getByText(how === "empty" ? "No visits through Cloudflare." : /Not known\. Cloudflare didn't give the numbers/)).toBeInTheDocument()
})

it("shows members the settings without a way to change them", async () => {
  role = "member"
  await openDomain("harborcafe.example", "web")
  expect(screen.getByRole("group", { name: "Encryption" })).toHaveTextContent("All the way")
  expect(screen.queryByRole("switch")).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Empty|Delete/ })).not.toBeInTheDocument()
})

// ── A project's domains ────────────────────────────────────────

it("adds a domain to the chosen app, proves it and puts it live", async () => {
  await openProject("atlas-docs", { app: "api" })
  expect(screen.getByRole("button", { name: "App: api" })).toBeInTheDocument()
  expect(screen.getByText("No domain of your own yet.")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Add a domain" }))
  await userEvent.type(screen.getByLabelText("Domain"), "https://API.atlas.example/start{Enter}")
  await waitFor(() => expect(list("Domains")[0]).toHaveTextContent("api.atlas.exampleWaiting for proof"))
  expect(store.addresses[0]).toMatchObject({ hostname: "api.atlas.example", project: "atlas-docs", app: "api" })
  const check = () => userEvent.click(screen.getByRole("button", { name: "Check again: api.atlas.example" }))
  await check()
  expect(await screen.findByRole("alert")).toHaveTextContent("TXT record not found yet.")
  await check()
  await waitFor(() => expect(list("Domains")[0]).toHaveTextContent("Connecting"))
  await check()
  await waitFor(() => expect(list("Domains")[0]).toHaveTextContent("Live"))
})

it("shows why a domain was refused and keeps what was typed", async () => {
  await openProject("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Add a domain" }))
  await userEvent.type(screen.getByLabelText("Domain"), "oldshop.example{Enter}")
  expect(await screen.findByRole("alert")).toHaveTextContent("This domain is already claimed.")
  expect(screen.getByLabelText("Domain")).toHaveValue("oldshop.example")
})

it.each([
  ["old-journal", {}, "This app was imported. Its addresses are still set up on the server."],
  ["harbor-cafe", { env: "new-menu" }, "A preview only has its automatic address."],
  ["spring-campaign", {}, "Add an app first. A domain opens an app."],
])("says why %s can't have one", async (project, values, note) => {
  await openProject(project, values)
  expect(screen.getByText(note)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Add a domain" })).not.toBeInTheDocument()
  expect(screen.queryByText("No domain of your own yet.")).not.toBeInTheDocument()
})

it("always shows the address from the panel", async () => {
  await openProject("field-notes")
  expect(screen.getByRole("link", { name: /^field-notes\.example/ })).toHaveAttribute("href", "https://field-notes.example")
})

// ── New domain ─────────────────────────────────────────────────

it("asks what a new domain opens, then for the domain, then shows its records", async () => {
  await openNew()
  await userEvent.type(screen.getByLabelText("Domain"), "docs.acme.example{Enter}")
  expect(screen.getByRole("alert")).toHaveTextContent("Choose the project and app that it opens.")
  await userEvent.selectOptions(screen.getByLabelText("Project it opens"), "Atlas Docs")
  await userEvent.selectOptions(await screen.findByLabelText("App"), "api")
  await userEvent.click(screen.getByRole("button", { name: "Add domain" }))
  expect(await screen.findByRole("group", { name: "TXT record for docs.acme.example" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Go to the domains of Atlas Docs" })).toHaveAttribute("href", "/projects/atlas-docs/domains?app=api")
  expect(store.addresses[0]).toMatchObject({ app: "api", env: "production" })
})

it("starts with the project it was opened from, and leaves a preview for Production", async () => {
  await openNew({ project: "harbor-cafe", env: "new-menu" })
  expect(screen.getByLabelText("Project it opens")).toHaveValue("harbor-cafe")
  expect(screen.queryByLabelText("App")).not.toBeInTheDocument()
  await userEvent.type(screen.getByLabelText("Domain"), "new.acme.example{Enter}")
  await waitFor(() => expect(store.addresses[0]).toMatchObject({ hostname: "new.acme.example", env: "production" }))
})

it("keeps to staging when it was opened from there", async () => {
  await openNew({ project: "atlas-docs", env: "staging" })
  await userEvent.type(screen.getByLabelText("Domain"), "new.acme.example{Enter}")
  await waitFor(() => expect(store.addresses[0]).toMatchObject({ env: "staging" }))
})

it("uses the project that was chosen last, however the answers arrive", async () => {
  await openNew()
  const sample = backend.getMockImplementation()!
  let late: () => void = () => {}
  backend.mockImplementation(async (path: string, init?: ApiInit) => {
    if (path === "/console/projects/atlas-docs") await new Promise<void>((go) => { late = go })
    return sample(path, init)
  })
  await userEvent.selectOptions(screen.getByLabelText("Project it opens"), "Atlas Docs")
  await userEvent.selectOptions(screen.getByLabelText("Project it opens"), "Field Notes")
  late()
  await userEvent.type(screen.getByLabelText("Domain"), "new.acme.example{Enter}")
  await waitFor(() => expect(store.addresses[0]).toMatchObject({ hostname: "new.acme.example", project: "field-notes" }))
})

it("leads to a first project when there is none", async () => {
  store.projects = []
  await openNew()
  expect(screen.getByRole("link", { name: "Add your first project" })).toHaveAttribute("href", "/new/project")
})

it("shows an address of an app that has no project", async () => {
  const lone: Address[] = [waiting({ hostname: "acme.example" }), address({ id: "a9", hostname: "other.example" })]
  instead["GET /domains/overview"] = {
    providers: [], domains: [entry("acme.example", { hostnames: [{ id: "a1", hostname: "acme.example", status: "pending", stack: "shop-1", service: null }] })],
  }
  instead["GET /domains?"] = lone
  await openDomain("acme.example", "web")
  expect(list("Addresses")).toHaveLength(1)
  expect(screen.queryByRole("link", { name: /^Opens/ })).not.toBeInTheDocument()
})
