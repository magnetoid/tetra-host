import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, Role } from "@/contract/plugins"
import type { ApiInit } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))

let store: Store
let role: Role
beforeEach(() => {
  store = createStore(new Date())
  role = "owner"
  api.mockReset()
  api.mockImplementation(async (path: string, init: ApiInit = {}) => {
    const { status, body } = handle(store, init.method ?? "GET", path, init.body, new Date())
    if (status >= 400) throw new ApiError(status, body)
    if (path === "/meta/capabilities") {
      const all = body as Capabilities
      return { ...all, person: { ...all.person, role } }
    }
    return structuredClone(body)
  })
})

const open = async (project: string, search: Record<string, string> = {}) =>
  renderServer(<>{await TabPage({ params: Promise.resolve({ project, tab: "dns" }), searchParams: Promise.resolve(search) })}<Toaster /></>)
const zone = (name: string) => store.zones.find((z) => z.name === name)!

it("shows where the domain's DNS is kept, its options and its records", async () => {
  await open("harbor-cafe")
  const place = screen.getByRole("region", { name: "Kept at Cloudflare, managed here" })
  expect(within(place).getByText("Active")).toBeInTheDocument()
  expect(within(place).getByRole("link", { name: "Encryption, HTTPS and DNSSEC" })).toHaveAttribute("href", "/domains/harborcafe.example/web")
  expect(screen.getByText("192.0.2.10")).toBeInTheDocument()
})

it("says what a record is for, with a link to the tab that manages it", async () => {
  await open("harbor-cafe")
  expect(screen.getByRole("link", { name: "Brings mail to harborcafe.example" }))
    .toHaveAttribute("href", "/projects/harbor-cafe/mail?mail=harborcafe.example")
  expect(screen.getAllByRole("link", { name: "Opens web in Harbor Cafe" })[0])
    .toHaveAttribute("href", "/projects/harbor-cafe/domains?app=web")
})

it("gives the name servers to set while they are not set yet", async () => {
  zone("harborcafe.example").status = "pending"
  await open("harbor-cafe")
  expect(screen.getByText("Waiting for its name servers")).toBeInTheDocument()
  expect(screen.getByText("ada.ns.cloudflare.example")).toBeInTheDocument()
  expect(screen.getByText("ns1.registrar.example")).toBeInTheDocument()
})

it("says so when the DNS is kept elsewhere, with the records to add there", async () => {
  store.zones = store.zones.filter((z) => z.name !== "harborcafe.example")
  await open("harbor-cafe")
  const place = screen.getByRole("region", { name: "Kept elsewhere" })
  expect(within(place).getByRole("link", { name: "Records its mail needs" })).toHaveAttribute("href", "/projects/harbor-cafe/mail")
  expect(screen.getByText(/These are the records its addresses need/)).toBeInTheDocument()
})

it("brings a domain of no project in, and takes it out again", async () => {
  const { unmount } = await open("field-notes")
  await userEvent.click(screen.getByRole("button", { name: "Move northlight.example here" }))
  await waitFor(() => expect(zone("northlight.example").project).toBe("field-notes"))
  unmount()
  await open("field-notes", { domain: "northlight.example" })
  await userEvent.click(screen.getByRole("button", { name: "Take out of project" }))
  await waitFor(() => expect(zone("northlight.example").project).toBeUndefined())
  expect(zone("northlight.example").records.length).toBeGreaterThan(0)
})

it("lets members look, not change", async () => {
  role = "member"
  await open("harbor-cafe")
  expect(screen.getByText("192.0.2.10")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Move .* here/ })).not.toBeInTheDocument()
})
