import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

async function open(project: string, search: Record<string, string> = {}) {
  const page = await TabPage({ params: Promise.resolve({ project, tab: "analytics" }), searchParams: Promise.resolve(search) })
  return renderServer(page)
}

it("shows a week of visitors, the top pages and where visitors came from", async () => {
  await open("harbor-cafe")
  const numbers = within(screen.getByRole("list", { name: "Totals" }))
  expect(numbers.getAllByRole("listitem").map((l) => l.textContent)).toEqual([
    "Visitors855", "Page views2,816", "Left after one page38%", "Average visit1 min 36 s",
  ])
  expect(screen.getByRole("img", { name: /^Page views per day, 7 days: \d+ \w{3} 308, / })).toBeInTheDocument()
  const pages = within(screen.getByRole("list", { name: "Top pages" }))
  expect(pages.getAllByRole("listitem")[0]).toHaveTextContent("/menu929")
  const from = within(screen.getByRole("list", { name: "Where visitors came from" }))
  expect(from.getAllByRole("listitem")[0]).toHaveTextContent("Direct or unknown")
  expect(screen.getByRole("link", { name: "7 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("href", "/projects/harbor-cafe/analytics?period=30d")
  expect(screen.getByRole("button", { name: "Copy tracking script" })).toBeInTheDocument()
})

it("reads the period from the address", async () => {
  await open("harbor-cafe", { period: "30d" })
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("img", { name: /^Page views per day, 30 days:/ })).toBeInTheDocument()
})

it("says why there is nothing to show", async () => {
  await open("spring-campaign")
  expect(screen.getByText("Add an app first. Visitors are counted per app.")).toBeInTheDocument()
  expect(screen.queryByRole("list", { name: "Totals" })).not.toBeInTheDocument()
})

it("asks the backend for the app and environment that are open", async () => {
  const seen = await backend<{ app: string }>("/console/projects/atlas-docs/analytics?env=staging&app=web&period=24h")
  expect(seen).toMatchObject({ app: "web", period: "24h" })
  expect((await backend<{ period: string }>("/console/projects/atlas-docs/analytics?period=forever")).period).toBe("7d")
})
