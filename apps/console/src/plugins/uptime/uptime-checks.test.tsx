import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", async () => (await import("@/test/list-view")).listView)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

async function open(project: string) {
  const page = await SectionPage({ params: Promise.resolve({ project, section: "alerts" }), searchParams: Promise.resolve({}) })
  return renderServer(<>{page}<Toaster /></>)
}
const checks = () => within(screen.getByRole("list", { name: "Uptime" })).getAllByRole("listitem")

it("lists the project's checks, their history and where alerts go", async () => {
  await open("harbor-cafe")
  expect(checks().map((c) => c.querySelector(".font-medium")?.textContent)).toEqual(["harbor-cafe.example", "Booking page"])
  expect(within(checks()[0]).getByText(/^Came back .+\. Went down .+\. First checked /)).toBeInTheDocument()
  expect(screen.getByText(/hear of it: Team chat/)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Notifications" })).toHaveAttribute("href", "/settings/notifications")
})

it("adds, pauses and removes a check", async () => {
  await open("spring-campaign")
  expect(screen.getByText("No checks in this project yet.")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Add check" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Enter the address, starting with https:// or http://.")
  await userEvent.type(screen.getByLabelText("Address"), "https://spring.example")
  await userEvent.click(screen.getByRole("button", { name: "Add check" }))
  expect(await screen.findByText("spring.example")).toBeInTheDocument()
  expect(api).toHaveBeenCalledWith("/console/projects/spring-campaign/uptime", { method: "POST", body: { name: "", url: "https://spring.example" } })

  await userEvent.click(within(checks()[0]).getByRole("button", { name: "Pause" }))
  expect(await within(checks()[0]).findByText("Paused")).toBeInTheDocument()

  await userEvent.click(within(checks()[0]).getByRole("button", { name: "Remove" }))
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove check" }))
  expect(await screen.findByText("No checks in this project yet.")).toBeInTheDocument()
})

it("moves a check of no project here", async () => {
  await open("atlas-docs")
  const unlinked = screen.getByRole("region", { name: "Checks in no project" })
  await userEvent.click(within(unlinked).getByRole("button", { name: "Move here" }))
  expect(await screen.findByText("Old shop is now in this project.")).toBeInTheDocument()
  expect(checks().map((c) => c.querySelector(".font-medium")?.textContent)).toEqual(["atlas-docs.example", "Old shop"])
  expect(screen.queryByRole("region", { name: "Checks in no project" })).not.toBeInTheDocument()
})

it("says on Overview what is down and how often it was", async () => {
  const page = await TabPage({ params: Promise.resolve({ project: "harbor-cafe", tab: "overview" }), searchParams: Promise.resolve({}) })
  await renderServer(page)
  const cards = within(screen.getByRole("region", { name: "From plugins" }))
  expect(cards.getByText("All 2 up")).toBeInTheDocument()
  expect(cards.getByText(/^1 outage in the last 30 days, counting since/)).toBeInTheDocument()
})

it("doesn't call a check up on Overview before it has run", async () => {
  await backend("/console/projects/atlas-docs/uptime", { method: "POST", body: { name: "Search", url: "https://atlas-docs.example/search" } })
  const page = await TabPage({ params: Promise.resolve({ project: "atlas-docs", tab: "overview" }), searchParams: Promise.resolve({}) })
  await renderServer(page)
  const cards = within(screen.getByRole("region", { name: "From plugins" }))
  expect(cards.getByText("1 up. Not checked yet: Search")).toBeInTheDocument()
  expect(cards.queryByText(/up$/)).not.toBeInTheDocument()
})
