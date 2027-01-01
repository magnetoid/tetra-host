import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { AnalyticsReport } from "@/contract/analytics"
import * as server from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

import { chosenFrom, ReportTools, ReportView } from "./report-view"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  server.resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

async function show(search: Record<string, string> = {}, changed: Partial<AnalyticsReport> = {}) {
  const chosen = chosenFrom(search)
  const report = { ...await server.api<AnalyticsReport>(`/console/analytics/report?${new URLSearchParams({ period: chosen.period, ...chosen.only })}`), ...changed }
  await renderServer(<><ReportTools report={report} href="/analytics" chosen={chosen} /><ReportView report={report} href="/analytics" chosen={chosen} /></>)
  return report
}

const row = (list: string, name: string) => within(screen.getByRole("list", { name: list })).getByRole("link", { name })

it("names countries, and keeps what isn't known", async () => {
  await show({ show: "countries" }, { countries: [{ label: "RS", count: 3 }, { label: "", count: 2 }, { label: "XX", count: 1 }] })
  expect(row("Countries", "Serbia")).toHaveAttribute("href", "/analytics?country=RS&show=countries")
  expect(row("Countries", "Unknown")).toHaveAttribute("href", "/analytics?country=unknown&show=countries")
  expect(screen.getByRole("link", { name: "IP Geolocation by DB-IP" })).toHaveAttribute("href", "https://db-ip.com")
})

it("is narrowed down by a click, and back again", async () => {
  await show({ country: "RS", source: "(direct)", period: "30d" })
  const only = within(screen.getByRole("list", { name: "Only these visitors" }))
  expect(only.getAllByRole("listitem").map((l) => l.textContent)).toEqual(["From: Direct or unknown", "Country: Serbia"])
  expect(only.getByRole("link", { name: "Show all again, not only Serbia" })).toHaveAttribute("href", "/analytics?period=30d&source=%28direct%29")
  // Requests are nobody's, and a year is only kept added up.
  expect(screen.queryByText("Requests")).not.toBeInTheDocument()
  expect(screen.queryByText("Typical answer")).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Robots" })).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "12 months" })).not.toBeInTheDocument()
})

it("doesn't narrow down to what was put together", async () => {
  await show({ show: "sources" }, { sources: [{ label: "google.com", count: 3 }, { label: "Other", count: 2 }] })
  const sources = within(screen.getByRole("list", { name: "Sources" }))
  expect(sources.getAllByRole("link").map((l) => l.textContent)).toEqual(["google.com"])
  expect(sources.getByText("Other")).toBeInTheDocument()
})

it("says when there is too much to narrow down, and how to go back", async () => {
  await show({ country: "RS", period: "90d" }, { note: "There are too many page views in this time to narrow it down.", counted: false })
  expect(screen.getByText(/^There are too many page views/)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Show all again, not only Serbia" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "7 days" })).toHaveAttribute("href", "/analytics?country=RS")
  expect(screen.queryByRole("list", { name: "Totals" })).not.toBeInTheDocument()
})

it("narrows a year down to its last 90 days", async () => {
  await show({ period: "12m", show: "devices" })
  expect(row("Devices", "Phone")).toHaveAttribute("href", "/analytics?period=90d&device=phone&show=devices")
  expect(chosenFrom({ period: "12m", device: "phone" }).period).toBe("90d")
})

it("says nothing about a change it can't tell, and when the speed isn't known", async () => {
  const { totals } = await server.api<AnalyticsReport>("/console/analytics/report")
  await show({}, {
    change: { visitors: null, pageviews: 0, visits: null, requests: null, failed: 50 }, daysBefore: null, totals: { ...totals, typical: null },
  })
  const cards = within(screen.getByRole("list", { name: "Totals" })).getAllByRole("listitem").map((l) => l.textContent)
  expect(cards[0]).toMatch(/^Visitors[\d,]+$/)
  expect(cards[1]).toMatch(/0%As many as in the 7 days before$/)
  expect(cards[3]).toMatch(/\+50%50% more than in the 7 days before$/)
  expect(cards[4]).toBe("Typical answerUnknown")
  expect(screen.queryByText("Before that")).not.toBeInTheDocument()
})

it("changes what the chart shows", async () => {
  const report = await show()
  await userEvent.click(screen.getByRole("button", { name: "Requests" }))
  const table = within(screen.getByRole("table", { name: "Requests per day, last 7 days" }))
  expect(table.getAllByRole("row")).toHaveLength(8)
  expect(table.getAllByRole("row")[1]).toHaveTextContent(report.days[0].requests!.toLocaleString("en-GB"))
})
