import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", async () => (await import("@/test/list-view")).listView)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const role = vi.hoisted(() => ({ is: "owner" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      const answer = await real.api<{ person: object }>(path, init)
      return path === "/meta/capabilities" ? { ...answer, person: { ...answer.person, role: role.is } } : answer
    },
  }
})

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  role.is = "owner"
  resetSampleStore()
  api.mockImplementation(backend)
  await backend("/console/projects/old-journal/services/web?confirm=web", { method: "DELETE" })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

const open = async () =>
  renderServer(await TabPage({
    params: Promise.resolve({ project: "old-journal", tab: "overview" }), searchParams: Promise.resolve({}),
  }))
const group = () => within(screen.getByRole("region", { name: "Removed, its data is kept" }))

it("says that the data of a removed app is there, also in a project without apps", async () => {
  await open()
  expect(group().getByRole("listitem")).toHaveTextContent(/^webRemoved 15 Dec\. The panel can't put the app back yet\./)
})

it("deletes it after the name was typed", async () => {
  await open()
  await userEvent.click(group().getByRole("button", { name: "Delete the data of web" }))
  const dialog = within(screen.getByRole("alertdialog", { name: "Delete the data of web?" }))
  expect(dialog.getByText(/^The data of web is deleted, and its backups on this server\./)).toBeInTheDocument()
  const confirm = dialog.getByRole("button", { name: "Delete the data" })
  expect(confirm).toBeDisabled()
  await userEvent.type(dialog.getByLabelText("Type web to confirm"), "web")
  await userEvent.click(confirm)
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  const { keptData } = await backend<{ keptData: unknown[] }>("/console/projects/old-journal")
  expect(keptData).toEqual([])
})

it("a member sees it but can't delete it", async () => {
  role.is = "member"
  await open()
  expect(group().getByRole("listitem")).toBeInTheDocument()
  expect(group().queryByRole("button")).not.toBeInTheDocument()
})
