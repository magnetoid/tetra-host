import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import NewPage from "@/app/(console)/new/[item]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, Role } from "@/contract/plugins"
import type { Storage } from "@/contract/projects"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", async () => (await import("@/test/list-view")).listView)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

let store: Store
let role: Role
let configured: boolean
beforeEach(() => {
  vi.clearAllMocks()
  store = createStore(new Date())
  // Off at first in the sample.
  store.off.delete("storage")
  role = "owner"
  configured = true
  const ask = async (path: string, init: { method?: string; body?: unknown } = {}) => {
    const answer = handle(store, init.method ?? "GET", path, init.body, new Date())
    if (answer.status >= 400) {
      const { ApiError } = await import("@/lib/errors")
      throw new ApiError(answer.status, answer.body)
    }
    const body = structuredClone(answer.body)
    if (path === "/meta/capabilities") (body as Capabilities).person.role = role
    if (/^\/console\/projects\/[^/]+\/storage$/.test(path) && !init.method) (body as Storage).configured = configured
    return body
  }
  client.mockImplementation(ask)
  server.mockImplementation(ask)
})

const settings = async (project: string) => {
  await renderServer(await TabPage({ params: Promise.resolve({ project, tab: "storage" }), searchParams: Promise.resolve({}) }))
  render(<Toaster />)
}
const buckets = () => within(screen.getByRole("list", { name: "File storage" })).getAllByRole("listitem")

it("makes a bucket from + New and shows its credentials once", async () => {
  await renderServer(await NewPage({ params: Promise.resolve({ item: "storage" }), searchParams: Promise.resolve({ project: "atlas-docs" }) }))
  expect(screen.getByLabelText("Project")).toHaveValue("atlas-docs")
  await userEvent.type(screen.getByLabelText("Name"), "Screenshots")
  await userEvent.click(screen.getByRole("button", { name: "Create bucket" }))
  const shown = await screen.findByRole("alertdialog")
  expect(within(shown).getByText("Screenshots is ready")).toBeInTheDocument()
  expect(within(shown).getByText(/Endpoint: https:\/\/sample-account\.r2\.cloudflarestorage\.com/)).toBeInTheDocument()
  expect(within(shown).getByText(/Bucket: acme-screenshots/)).toBeInTheDocument()
  expect(within(shown).getByText(/Secret access key: sample-secret-for-acme-screenshots/)).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/atlas-docs/storage", { method: "POST", body: { name: "Screenshots" } })
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/storage"))
})

it("says so when file storage isn't set up, and offers no form", async () => {
  configured = false
  await renderServer(await NewPage({ params: Promise.resolve({ item: "storage" }), searchParams: Promise.resolve({}) }))
  expect(screen.getByText("File storage isn't set up on this platform yet.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Create bucket" })).not.toBeInTheDocument()
})

it("lists a project's buckets and deletes one only with its name typed", async () => {
  await settings("harbor-cafe")
  expect(buckets().map((b) => b.querySelector(".font-medium")?.textContent)).toEqual(["Menu photos"])
  expect(within(buckets()[0]).getByText("acme-menu-photos")).toBeInTheDocument()
  await userEvent.click(within(buckets()[0]).getByRole("button", { name: "Delete" }))
  const asking = await screen.findByRole("alertdialog")
  expect(within(asking).getByText("Its files are deleted with it. This can't be undone.")).toBeInTheDocument()
  const confirm = within(asking).getByRole("button", { name: "Delete bucket" })
  expect(confirm).toBeDisabled()
  await userEvent.type(within(asking).getByLabelText("Type Menu photos to confirm"), "Menu photos")
  await userEvent.click(confirm)
  expect(await screen.findByText("Menu photos is deleted.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/harbor-cafe/storage/acme-menu-photos?confirm=Menu+photos", { method: "DELETE" })
  expect(screen.getByText("No buckets in this project yet.")).toBeInTheDocument()
})

it("moves a bucket of no project here", async () => {
  await settings("atlas-docs")
  const unlinked = screen.getByRole("region", { name: "Buckets in no project" })
  await userEvent.click(within(unlinked).getByRole("button", { name: "Move here" }))
  expect(await screen.findByText("Old uploads is now in this project.")).toBeInTheDocument()
  expect(buckets().map((b) => b.querySelector(".font-medium")?.textContent)).toEqual(["Old uploads"])
})

it("shows a member the buckets but no button that would be refused", async () => {
  role = "member"
  await settings("atlas-docs")
  const section = within(screen.getByRole("heading", { name: "File storage" }).closest("section") as HTMLElement)
  expect(section.getByText("Old uploads")).toBeInTheDocument()
  expect(section.queryByRole("button")).not.toBeInTheDocument()
  expect(section.queryByRole("link", { name: "New bucket" })).not.toBeInTheDocument()
})

it("lists the project's buckets among its services on Overview", async () => {
  await renderServer(await TabPage({ params: Promise.resolve({ project: "harbor-cafe", tab: "overview" }), searchParams: Promise.resolve({}) }))
  // Overview loads the parts of several plugins first, which takes a while on a busy machine.
  const bucket = await screen.findByRole("link", { name: "Menu photos" }, { timeout: 4000 })
  expect(bucket).toHaveAttribute("href", "/projects/harbor-cafe/storage")
})

it("moves a bucket of no project into a project from team Settings", async () => {
  await renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "storage" }) })}<Toaster /></>)
  const list = within(screen.getByRole("list", { name: "Buckets in no project" }))
  await userEvent.selectOptions(list.getByLabelText("Project for Old uploads"), "atlas-docs")
  await userEvent.click(list.getByRole("button", { name: "Move" }))
  expect(await screen.findByText("Old uploads is now in Atlas Docs.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/atlas-docs/storage/acme-old-uploads/move", { method: "POST" })
})

it("shows a member the team's buckets of no project but no Move", async () => {
  role = "member"
  await renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "storage" }) })}<Toaster /></>)
  const list = within(screen.getByRole("list", { name: "Buckets in no project" }))
  expect(list.getByText("Old uploads")).toBeInTheDocument()
  expect(list.queryByRole("button")).toBeNull()
  expect(list.queryByLabelText("Project for Old uploads")).toBeNull()
})
