import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { AnalyticsReport } from "@/contract/analytics"
import * as server from "@/lib/api-server"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
})

async function open(project: string, search: Record<string, string> = {}) {
  const page = await TabPage({ params: Promise.resolve({ project, tab: "analytics" }), searchParams: Promise.resolve(search) })
  return renderServer(page)
}

const texts = (list: string) => within(screen.getByRole("list", { name: list })).getAllByRole("listitem").map((l) => l.textContent)

it("shows a week of the app's numbers, and what they are made of", async () => {
  await open("harbor-cafe")
  expect(texts("Totals")).toEqual([
    "Visitors855+9%9% more than in the 7 days before", "Page views2,816+12%12% more than in the 7 days before",
    "Requests25,344+6%6% more than in the 7 days before", "Failed10-25%25% fewer than in the 7 days before", "Typical answerUnder 0.3 s",
  ])
  expect(texts("More numbers")).toEqual(["Left after one page38%", "Average visit1 min 36 s", "From robots21%", "Sent343 MB"])
  expect(screen.getByRole("table", { name: "Visits per day, last 7 days" })).toBeInTheDocument()
  expect(texts("Pages")[0]).toBe("/menu92933%")
  const details = within(screen.getByRole("navigation", { name: "Details" }))
  expect(details.getAllByRole("link").map((l) => l.textContent)).toEqual(["Pages", "Sources", "Countries", "Devices", "Robots", "Failed addresses"])
  expect(screen.getByRole("link", { name: "7 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("link", { name: "12 months" })).toHaveAttribute("href", "/projects/harbor-cafe/analytics?period=12m")
  // Nothing has to be added to the site.
  expect(document.body.textContent).not.toMatch(/<script|Add this line/)
})

it("reads the period and the open part from the address", async () => {
  await open("harbor-cafe", { period: "30d", show: "failed" })
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("link", { name: "24 hours" })).toHaveAttribute("href", "/projects/harbor-cafe/analytics?show=failed&period=24h")
  expect(texts("Failed addresses")[0]).toMatch(/^404 \/wp-login\.php/)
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

it("shows what Cloudflare counted for the app's domains", async () => {
  await open("harbor-cafe")
  const numbers = within(await screen.findByRole("list", { name: "harborcafe.example at Cloudflare" }))
  expect(numbers.getAllByRole("listitem").map((l) => l.textContent)).toEqual([
    expect.stringMatching(/^Requests\d\d,\d{3}$/), "Answered by Cloudflare60%", "Visitors a day160", "Threats21",
  ])
})

it("leaves Cloudflare out when none of the app's domains is there", async () => {
  await open("atlas-docs")
  expect(screen.getByRole("list", { name: "Totals" })).toBeInTheDocument()
  expect(screen.queryByText("At Cloudflare")).not.toBeInTheDocument()
})

it("says when counting starts", async () => {
  const seen = await backend<AnalyticsReport>("/console/projects/harbor-cafe/analytics/report")
  const real = server.api
  vi.spyOn(server, "api").mockImplementation(async (path, ...rest) =>
    String(path).includes("harbor-cafe/analytics/report?") ? { ...seen, counted: false } : real(path, ...rest))
  await open("harbor-cafe")
  expect(screen.getByText(/^Nothing counted yet\. .* starts with its next deployment\.$/)).toBeInTheDocument()
  expect(screen.queryByRole("list", { name: "Totals" })).not.toBeInTheDocument()
})
