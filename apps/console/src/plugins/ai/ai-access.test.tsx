import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import NewPage from "@/app/(console)/new/[item]/page"
import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, Role } from "@/contract/plugins"
import type { AiAccess } from "@/contract/projects"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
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
  store.off.delete("ai")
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
    if (/^\/console\/projects\/[^/]+\/ai-access$/.test(path) && !init.method) (body as AiAccess).configured = configured
    return body
  }
  client.mockImplementation(ask)
  server.mockImplementation(ask)
})

const settings = async (project: string) => {
  await renderServer(await SectionPage({ params: Promise.resolve({ project, section: "ai-access" }), searchParams: Promise.resolve({}) }))
  render(<Toaster />)
}
const keys = () => within(screen.getByRole("list", { name: "AI access" })).getAllByRole("listitem")

it("makes a key from + New and shows it once, with how to use it", async () => {
  await renderServer(await NewPage({ params: Promise.resolve({ item: "ai-access" }), searchParams: Promise.resolve({ project: "atlas-docs" }) }))
  expect(screen.getByLabelText("Project")).toHaveValue("atlas-docs")
  await userEvent.type(screen.getByLabelText("Name"), "Search answers")
  await userEvent.clear(screen.getByLabelText("Monthly limit in dollars"))
  await userEvent.type(screen.getByLabelText("Monthly limit in dollars"), "15")
  await userEvent.click(screen.getByRole("button", { name: "Create key" }))
  const shown = await screen.findByRole("alertdialog")
  expect(within(shown).getByText("Search answers is ready")).toBeInTheDocument()
  expect(within(shown).getByText(/Key: sk-or-v1-sample-/)).toBeInTheDocument()
  expect(within(shown).getByText(/https:\/\/openrouter\.ai\/api\/v1/)).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/atlas-docs/ai-access", { method: "POST", body: { label: "Search answers", limit: 15 } })
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/settings/ai-access"))
})

it("says so when AI access isn't set up, and offers no form", async () => {
  configured = false
  await renderServer(await NewPage({ params: Promise.resolve({ item: "ai-access" }), searchParams: Promise.resolve({}) }))
  expect(screen.getByText("AI access isn't set up on this platform yet.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Create key" })).not.toBeInTheDocument()
})

it("shows each key's use against its limit, and changes the limit", async () => {
  await settings("harbor-cafe")
  const [key] = keys()
  expect(within(key).getByText("Menu assistant")).toBeInTheDocument()
  expect(within(key).getByText("$6.40 of $20 this month")).toBeInTheDocument()
  expect(within(key).getByRole("meter", { name: "Menu assistant, used this month" })).toHaveAttribute("aria-valuenow", "32")

  await userEvent.click(within(key).getByRole("button", { name: "Change limit" }))
  const limit = within(key).getByLabelText("Monthly limit for Menu assistant")
  await userEvent.clear(limit)
  await userEvent.type(limit, "5")
  await userEvent.click(within(key).getByRole("button", { name: "Save" }))
  expect(await within(key).findByRole("alert")).toHaveTextContent("This key has used $6.40 this month, so the limit can't be lower.")
  await userEvent.clear(limit)
  await userEvent.type(limit, "40")
  await userEvent.click(within(key).getByRole("button", { name: "Save" }))
  expect(await within(keys()[0]).findByText("$6.40 of $40 this month")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/harbor-cafe/ai-access/key-menu", { method: "PATCH", body: { limit: 40 } })
})

it("pauses a key and revokes it after saying what stops", async () => {
  await settings("harbor-cafe")
  await userEvent.click(within(keys()[0]).getByRole("button", { name: "Pause" }))
  expect(await within(keys()[0]).findByText("Paused. Apps using it get no answers.")).toBeInTheDocument()
  await userEvent.click(within(keys()[0]).getByRole("button", { name: "Revoke" }))
  const asking = await screen.findByRole("alertdialog")
  expect(within(asking).getByText("Apps using this key stop getting answers. This can't be undone.")).toBeInTheDocument()
  await userEvent.click(within(asking).getByRole("button", { name: "Revoke key" }))
  expect(await screen.findByText("Menu assistant is revoked.")).toBeInTheDocument()
  expect(screen.getByText("No keys in this project yet.")).toBeInTheDocument()
})

it("moves a key of no project here", async () => {
  await settings("atlas-docs")
  const unlinked = screen.getByRole("region", { name: "Keys in no project" })
  await userEvent.click(within(unlinked).getByRole("button", { name: "Move here" }))
  expect(await screen.findByText("Experiments is now in this project.")).toBeInTheDocument()
  expect(within(keys()[0]).getByText("$9.50 of $10 this month")).toBeInTheDocument()
})

it("shows a member the keys and limits but no button that would be refused", async () => {
  role = "member"
  await settings("harbor-cafe")
  const section = within(screen.getByRole("heading", { name: "AI access" }).closest("section") as HTMLElement)
  expect(section.getByText("$6.40 of $20 this month")).toBeInTheDocument()
  expect(section.queryByRole("button")).not.toBeInTheDocument()
  expect(section.queryByRole("link", { name: "New key" })).not.toBeInTheDocument()
})

it("moves a key of no project into a project from team Settings", async () => {
  await renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "ai-access" }) })}<Toaster /></>)
  const list = within(screen.getByRole("list", { name: "AI keys in no project" }))
  expect(list.getByText("$9.50 of $10 this month")).toBeInTheDocument()
  await userEvent.selectOptions(list.getByLabelText("Project for Experiments"), "atlas-docs")
  await userEvent.click(list.getByRole("button", { name: "Move" }))
  expect(await screen.findByText("Experiments is now in Atlas Docs.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/console/projects/atlas-docs/ai-access/key-experiments/move", { method: "POST" })
})

it("shows a member the team's keys of no project but no Move", async () => {
  role = "member"
  await renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "ai-access" }) })}<Toaster /></>)
  const list = within(screen.getByRole("list", { name: "AI keys in no project" }))
  expect(list.getByText("Experiments")).toBeInTheDocument()
  expect(list.queryByRole("button")).toBeNull()
})
