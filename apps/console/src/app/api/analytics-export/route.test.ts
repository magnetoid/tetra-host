import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { resetSampleStore } from "@/lib/api-server"

import { GET } from "./route"

vi.mock("next/headers", () => ({ headers: async () => new Headers() }))
vi.mock("@/lib/session", () => ({ readToken: async () => "a-token" }))

beforeEach(() => resetSampleStore())
afterEach(() => vi.unstubAllEnvs())

const ask = (query = "") => GET(new Request(`http://console.test/api/analytics-export${query}`))

it("gives the sample's numbers as a file, narrowed down", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  const answer = await ask("?period=30d&country=RS")
  expect(answer.headers.get("Content-Disposition")).toBe('attachment; filename="analytics.csv"')
  const lines = (await answer.text()).trim().split("\r\n")
  expect(lines[0]).toBe("part,name,count")
  expect(lines.filter((line) => line.startsWith("countries,"))).toHaveLength(1)
})

it("passes on only what belongs to a report", async () => {
  vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1")
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response("part\r\n"))
  vi.stubGlobal("fetch", fetch)
  await ask("?period=7d&app=shop&source=%28direct%29&team=other")
  const url = new URL(String(fetch.mock.calls[0][0]))
  expect(url.pathname).toBe("/api/v1/console/analytics/report.csv")
  expect(Object.fromEntries(url.searchParams)).toEqual({ period: "7d", app: "shop", source: "(direct)" })
})
