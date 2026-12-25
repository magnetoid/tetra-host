import { act, screen, waitFor, within } from "@testing-library/react"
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
  renderServer(await NewPage({ params: Promise.resolve({ item: "database" }), searchParams: Promise.resolve(search) }))
const create = () => screen.getByRole("button", { name: "Create database" })
const options = (label: string) =>
  within(screen.getByLabelText(label)).getAllByRole("option").map((o) => o.textContent)

it("goes into the project and environment it was opened from, and opens its page", async () => {
  await open({ project: "atlas-docs", env: "staging" })
  expect(screen.getByText("Goes to Atlas Docs, Staging.")).toBeInTheDocument()
  expect(screen.queryByLabelText("Project")).not.toBeInTheDocument()
  await userEvent.type(screen.getByLabelText("Name"), "orders")
  await userEvent.selectOptions(screen.getByLabelText("Engine"), "mysql")
  expect(options("Version")).toEqual(["8.4", "8.0"])
  await userEvent.dblClick(create())
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")).toEqual([
    ["/databases", { method: "POST", body: { name: "orders", engine: "mysql", version: "8.4", environment_id: "atlas-docs:staging" } }],
  ])
  await waitFor(() =>
    expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/^\/projects\/atlas-docs\/databases\/db-orders-\d+\?env=staging$/)),
  )
})

it("leaves previews out", async () => {
  const { unmount } = await open({ project: "harbor-cafe", env: "new-menu" })
  expect(screen.getByText("Goes to Harbor Cafe, Production.")).toBeInTheDocument()
  unmount()
  await open()
  await userEvent.selectOptions(screen.getByLabelText("Project"), "harbor-cafe")
  await waitFor(() => expect(options("Environment")).toEqual(["Production"]))
})

it("asks for a project when opened from outside one, then lists its environments", async () => {
  await open()
  expect(screen.getByLabelText("Project")).toHaveValue("")
  expect(screen.queryByLabelText("Environment")).not.toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText("Project"), "atlas-docs")
  expect(api).toHaveBeenCalledWith("/console/projects/atlas-docs")
  await waitFor(() => expect(options("Environment")).toEqual(["Production", "Staging"]))
})

it("says what a name may be before sending it", async () => {
  await open({ project: "harbor-cafe" })
  await userEvent.type(screen.getByLabelText("Name"), "ab")
  expect(screen.getByText("Use 3 to 32 lowercase letters, digits and single dashes, starting with a letter.")).toBeInTheDocument()
  expect(create()).toBeDisabled()
  await userEvent.type(screen.getByLabelText("Name"), "c")
  expect(create()).toBeEnabled()
})

it("shows the backend's reason when it refuses", async () => {
  await open({ project: "harbor-cafe" })
  await userEvent.type(screen.getByLabelText("Name"), "cache")
  await userEvent.click(create())
  expect(await screen.findByRole("alert")).toHaveTextContent("A database called cache already exists.")
  expect(router.push).not.toHaveBeenCalled()
})

it("doesn't call it failed when no answer came in time, since it may be starting", async () => {
  await open({ project: "harbor-cafe" })
  await userEvent.type(screen.getByLabelText("Name"), "orders")
  api.mockRejectedValueOnce(new ApiError(504, null))
  await userEvent.click(create())
  const problem = await screen.findByRole("alert")
  expect(problem).toHaveTextContent("No answer came yet. It may still be starting. Look in Overview before you try again.")
  expect(within(problem).getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/projects/harbor-cafe/overview")
})

it("keeps to the project chosen last when an earlier one answers later", async () => {
  await open()
  let answerFirst = () => {}
  api.mockImplementationOnce((path: string) => new Promise((resolve) => { answerFirst = () => resolve(backend(path)) }))
  await userEvent.selectOptions(screen.getByLabelText("Project"), "atlas-docs")
  await userEvent.selectOptions(screen.getByLabelText("Project"), "harbor-cafe")
  await waitFor(() => expect(options("Environment")).toEqual(["Production"]))
  await act(async () => { answerFirst(); await new Promise((resolve) => setTimeout(resolve, 20)) })
  expect(options("Environment")).toEqual(["Production"])
})
