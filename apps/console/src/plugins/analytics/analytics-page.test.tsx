import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import type { AllAnalytics } from "@/contract/analytics"
import * as server from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  server.resetSampleStore()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
})

async function open(search: Record<string, string> = {}) {
  await renderServer(await MenuPage({ params: Promise.resolve({ menu: "analytics" }), searchParams: Promise.resolve(search) }))
}

const project = (name: string) => within(screen.getByRole("region", { name }))

it("adds up all apps, and each project's own", async () => {
  await open()
  expect(screen.getByRole("heading", { name: "Analytics", level: 1 })).toBeInTheDocument()
  const seen = await server.api<AllAnalytics>("/console/analytics")
  const n = (value: number) => value.toLocaleString("en-GB")
  const totals = within(screen.getByRole("list", { name: "Totals" })).getAllByRole("listitem").map((l) => l.textContent)
  expect(totals[0]).toContain(`Visitors${n(seen.visitors)}`)
  expect(totals[1]).toContain(`Page views${n(seen.pageviews)}`)
  expect(totals[2]).toContain(`Requests${n(seen.requests)}`)
  const atlas = seen.projects.find((p) => p.slug === "atlas-docs")!
  expect(atlas.apps.length).toBeGreaterThan(1)
  expect(atlas.visitors).toBe(atlas.apps.reduce((sum, a) => sum + a.visitors, 0))
  const docs = project(atlas.name)
  expect(docs.getByText(`${n(atlas.visitors)} visitors`)).toBeInTheDocument()
  expect(docs.getAllByRole("listitem")).toHaveLength(atlas.apps.length)
  expect(docs.getByRole("img", { name: /^Visits per day, 7 days: / })).toBeInTheDocument()
})

it("opens an app's own numbers for the same period", async () => {
  await open({ period: "30d" })
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("link", { name: "24 hours" })).toHaveAttribute("href", "/analytics?period=24h")
  expect(screen.getByRole("link", { name: "7 days" })).toHaveAttribute("href", "/analytics")
  const links = project("Atlas Docs").getAllByRole("link").map((l) => l.getAttribute("href"))
  expect(links[0]).toBe("/projects/atlas-docs/analytics?period=30d")
  expect(links.slice(1).every((href) => /^\/projects\/atlas-docs\/analytics\?app=[\w-]+&period=30d$/.test(href!))).toBe(true)
})

it("says which apps aren't counted yet", async () => {
  const report = await server.api("/console/analytics/report")
  vi.spyOn(server, "api").mockImplementation(async (path: string) => {
    if (path.startsWith("/console/analytics/report")) return report
    if (!path.startsWith("/console/analytics")) throw new Error(path)
    return {
      period: "7d", requests: 0, visitors: 0, pageviews: 0,
      projects: [{ slug: "shop", name: "Shop", requests: 0, visitors: 0, pageviews: 0, days: [0, 0, 0, 0, 0, 0, 0], apps: [
        { name: "web", address: "shop.example", requests: 0, visitors: 0, pageviews: 0, counted: false },
      ] }],
    }
  })
  const { AnalyticsPage } = await import("./analytics-page")
  await renderServer(await AnalyticsPage({ searchParams: {} }))
  expect(project("Shop").getByRole("listitem")).toHaveTextContent("Not counted yet. Starts with its next deployment.")
})

it("says what to do without any app", async () => {
  vi.spyOn(server, "api").mockResolvedValue({ period: "7d", requests: 0, visitors: 0, pageviews: 0, projects: [] })
  const { AnalyticsPage } = await import("./analytics-page")
  await renderServer(await AnalyticsPage({ searchParams: {} }))
  expect(screen.getByText("No apps yet")).toBeInTheDocument()
  expect(screen.queryByRole("list", { name: "Totals" })).not.toBeInTheDocument()
})
