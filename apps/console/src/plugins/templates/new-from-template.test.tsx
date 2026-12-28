import { existsSync } from "node:fs"

import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import NewPage from "@/app/(console)/new/[item]/page"
import { ApiError } from "@/lib/errors"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

const open = async (search: Record<string, string> = {}) =>
  renderServer(await NewPage({ params: Promise.resolve({ item: "template" }), searchParams: Promise.resolve(search) }))
const cards = () => within(screen.getByRole("list", { name: "Templates" })).getAllByRole("button").map((b) => b.textContent)

it("finds a template by its name or what it does, and by category", async () => {
  // What it does is read out with its name.
  await open({ project: "harbor-cafe" })
  expect(cards()).toHaveLength(12)
  expect(screen.getByRole("button", { name: "Ghost" })).toHaveAccessibleDescription("A publishing platform for a blog or a newsletter.")
  await userEvent.type(screen.getByLabelText("Search templates"), "blog")
  expect(cards()).toEqual(["Ghost", "WordPress"])
  await userEvent.clear(screen.getByLabelText("Search templates"))
  await userEvent.click(screen.getByRole("button", { name: "Monitoring" }))
  expect(cards()).toEqual(["Gatus", "Grafana", "Uptime Kuma"])
})

it("shows the logos that come with the console", async () => {
  await open({ project: "harbor-cafe" })
  const ghost = screen.getByRole("button", { name: "Ghost" }).closest("li")!.querySelector("img")!
  expect(ghost).toHaveAttribute("src", "/catalog/logos/ghost.svg")
  const missing = [...document.querySelectorAll("li img")].filter((i) => !existsSync(`public${i.getAttribute("src")}`))
  expect(missing).toEqual([])
})

it("installs into the environment it was opened from, then opens Overview", async () => {
  await open({ project: "atlas-docs", env: "staging" })
  await userEvent.click(screen.getByRole("button", { name: "Ghost" }))
  expect(screen.getByLabelText("Name")).toHaveValue("ghost")
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "docs-blog")
  await userEvent.dblClick(screen.getByRole("button", { name: "Install" }))
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")).toEqual([
    ["/apps/install", { method: "POST", body: { slug: "ghost", name: "docs-blog", domain: null, environment_id: "atlas-docs:staging" } }],
  ])
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/overview?env=staging"))
})

it("shows a taken name as the backend says it", async () => {
  await open({ project: "harbor-cafe" })
  await userEvent.click(screen.getByRole("button", { name: "Ghost" }))
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "shared")
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The name 'shared' is taken. Choose another name.")
})

it("asks for a project when opened from outside one", async () => {
  await open()
  await userEvent.click(screen.getByRole("button", { name: "Ghost" }))
  expect(screen.getByRole("button", { name: "Install" })).toBeDisabled()
  await userEvent.selectOptions(screen.getByLabelText("Project"), "harbor-cafe")
  await waitFor(() => expect(screen.getByLabelText("Environment")).toHaveValue("harbor-cafe:production"))
  expect(screen.getByRole("button", { name: "Install" })).toBeEnabled()
})

it("doesn't call it failed when no answer came in time, since it may be starting", async () => {
  await open({ project: "harbor-cafe" })
  await userEvent.click(screen.getByRole("button", { name: "Ghost" }))
  api.mockRejectedValueOnce(new ApiError(503, { detail: "The server didn't answer. Try again.", code: "no_answer" }))
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  const problem = await screen.findByRole("alert")
  expect(problem).toHaveTextContent("No answer came yet. It may still be starting. Look in Overview before you try again.")
  expect(within(problem).getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/projects/harbor-cafe/overview")
})
