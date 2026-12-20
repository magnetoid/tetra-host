import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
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

async function overview(project: string) {
  const page = await TabPage({ params: Promise.resolve({ project, tab: "overview" }), searchParams: Promise.resolve({}) })
  await renderServer(page)
  return within(screen.getByRole("region", { name: "From plugins" }))
}

it("lists the newest crashes and explains one", async () => {
  const card = await overview("harbor-cafe")
  expect(card.getByText("2 seen since the last deployment")).toBeInTheDocument()
  const crashes = within(card.getByRole("list", { name: "Newest crashes" })).getAllByRole("listitem")
  expect(crashes.map((c) => c.querySelector("p")?.textContent)).toEqual([
    "TypeError: Cannot read properties of undefined (reading 'price')", "ECONNREFUSED 127.0.0.1:5432",
  ])
  await userEvent.click(within(crashes[1]).getByRole("button", { name: "Explain" }))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/errors/e2/explain")
  expect(await within(crashes[1]).findByText(/The app can't reach its database/)).toBeInTheDocument()
  expect(within(crashes[1]).getByRole("list", { name: "How to fix it" })).toBeInTheDocument()
  expect(within(crashes[1]).getByRole("button", { name: "Hide" })).toBeInTheDocument()
})

it("shows where to send crashes when none came yet", async () => {
  const card = await overview("atlas-docs")
  expect(card.getByText("None yet. To collect them, point your app's Sentry SDK at this address:")).toBeInTheDocument()
  expect(card.getByRole("button", { name: "Copy crash address" })).toBeInTheDocument()
})
