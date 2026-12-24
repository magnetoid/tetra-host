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
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))

let store: Store
let role: Role
let silent: boolean
beforeEach(() => {
  store = createStore(new Date())
  role = "owner"
  silent = false
  router.refresh.mockReset()
  api.mockReset()
  api.mockImplementation(async (path: string, init: ApiInit = {}) => {
    if (silent && path.endsWith("/mail")) throw new ApiError(503, { detail: "Mail can't be reached right now." })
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
  renderServer(<>{await TabPage({ params: Promise.resolve({ project, tab: "mail" }), searchParams: Promise.resolve(search) })}<Toaster /></>)
const projectOf = (name: string) => store.mail.domains.find((d) => d.name === name)?.project

it("manages the project's mail in the project", async () => {
  await open("harbor-cafe")
  expect(screen.getByRole("heading", { name: "harborcafe.example" })).toBeInTheDocument()
  expect(screen.getByRole("listitem", { name: "hello@harborcafe.example" })).toBeInTheDocument()
  expect(screen.getByText("orders@harborcafe.example")).toBeInTheDocument()
  expect(screen.queryByText("sam@northlight.example")).not.toBeInTheDocument()
})

it("brings in a mail domain of no project", async () => {
  await open("harbor-cafe")
  const free = within(screen.getByRole("list", { name: "Mail domains in no project" }))
  expect(free.getByText("3 mailboxes, 2 aliases")).toBeInTheDocument()
  await userEvent.click(free.getByRole("button", { name: "Move northlight.example here" }))
  expect(await screen.findByText("The mail of northlight.example is now in this project.")).toBeInTheDocument()
  expect(projectOf("northlight.example")).toBe("harbor-cafe")
  expect(router.refresh).toHaveBeenCalled()
})

it("shows one of several domains at a time", async () => {
  store.mail.domains.forEach((d) => { d.project = "harbor-cafe" })
  await open("harbor-cafe", { mail: "northlight.example" })
  const chosen = within(screen.getByRole("navigation", { name: "Mail domains" })).getByRole("link", { name: "northlight.example" })
  expect(chosen).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("listitem", { name: "sam@northlight.example" })).toBeInTheDocument()
})

it("holds mail of its own domains by itself, so there is nothing to take out", async () => {
  expect(projectOf("harborcafe.example")).toBeNull()
  await open("harbor-cafe")
  expect(screen.getByRole("heading", { name: "harborcafe.example" })).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Take out of project" })).not.toBeInTheDocument()
})

it("takes a domain out of the project and keeps its mail", async () => {
  store.mail.domains.find((d) => d.name === "northlight.example")!.project = "harbor-cafe"
  await open("harbor-cafe", { mail: "northlight.example" })
  await userEvent.click(screen.getByRole("button", { name: "Take out of project" }))
  await waitFor(() => expect(projectOf("northlight.example")).toBeNull())
  expect(store.mail.mailboxes.some((m) => m.domain === "northlight.example")).toBe(true)
})

it("sets mail up on a domain that opens the project's app, in the project", async () => {
  store.mail.domains = store.mail.domains.filter((d) => d.name !== "harborcafe.example")
  await open("harbor-cafe")
  const offer = screen.getByRole("region", { name: "No mail on harborcafe.example yet" })
  await userEvent.click(within(offer).getByRole("button", { name: "Set up mail" }))
  await waitFor(() => expect(projectOf("harborcafe.example")).toBe("harbor-cafe"))
})

it("says where to begin when there is no domain at all", async () => {
  store.mail.domains = []
  store.addresses = []
  await open("field-notes")
  expect(screen.getByRole("heading", { name: "No mail in this project yet" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "This project's domains" })).toHaveAttribute("href", "/projects/field-notes/domains")
})

it("lets members look, not change", async () => {
  role = "member"
  await open("harbor-cafe")
  expect(screen.getByRole("listitem", { name: "hello@harborcafe.example" })).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Take out of project" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Move .* here/ })).not.toBeInTheDocument()
})

it("says when the mail server is silent", async () => {
  silent = true
  await open("harbor-cafe")
  expect(screen.getByText(/Mail can't be reached right now/)).toBeInTheDocument()
})
