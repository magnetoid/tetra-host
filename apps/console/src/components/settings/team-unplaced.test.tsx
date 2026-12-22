import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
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

const open = async (section: string) =>
  renderServer(<>{await SettingsPage({ params: Promise.resolve({ section }) })}<Toaster /></>)

it("moves an uptime check of no project into the chosen project", async () => {
  await open("uptime")
  const list = within(screen.getByRole("list", { name: "Uptime checks in no project" }))
  await userEvent.selectOptions(list.getByLabelText("Project for Old shop"), "atlas-docs")
  await userEvent.click(list.getByRole("button", { name: "Move" }))
  expect(await screen.findByText("Old shop is now in Atlas Docs.")).toBeInTheDocument()
  expect(api).toHaveBeenCalledWith("/console/projects/atlas-docs/uptime/check-shop/move", { method: "POST" })
  expect(screen.getByText("Every one belongs to a project now.")).toBeInTheDocument()
})

it("lists the cron jobs of no project in words", async () => {
  await open("cron-jobs")
  const list = within(screen.getByRole("list", { name: "Cron jobs in no project" }))
  expect(list.getByText("Every day at 02:30, POST https://atlas-docs.example/tasks/sitemap")).toBeInTheDocument()
  await userEvent.click(list.getByRole("button", { name: "Move" }))
  expect(await screen.findByText("Rebuild the sitemap is now in Harbor Cafe.")).toBeInTheDocument()
})
