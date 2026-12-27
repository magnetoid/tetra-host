import { render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import config from "../../../next.config"
import { api, resetSampleStore } from "@/lib/api-server"
import { SAMPLE_REQUESTS } from "@/sample/ai-apps"

import ConnectPage from "./page"

const asked = vi.hoisted(() => ({ path: "" }))
vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined }), headers: async () => new Headers({ "x-tetra-path": asked.path }),
}))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const open = async (query: string) => {
  asked.path = `/connect${query}`
  render(await ConnectPage())
}

it("asks about each app that the sample knows", async () => {
  for (const [app, query] of Object.entries(SAMPLE_REQUESTS)) {
    await open(`?${query}`)
    expect(screen.getByRole("heading", { level: 1, name: `Connect ${app} to Tetra?` })).toBeInTheDocument()
  }
  expect(screen.getByText("Goes to localhost")).toBeInTheDocument()
})

it.each(["", "?client_id=https%3A%2F%2Fevil.example%2Fapp"])("says why an app isn't known, and leads nowhere: %j", async (query) => {
  await open(query)
  expect(screen.getByRole("heading", { level: 1, name: "This app can't connect" })).toBeInTheDocument()
  expect(screen.getByRole("alert")).toBeInTheDocument()
  expect(screen.getByRole("link")).toHaveAttribute("href", "/projects")
  expect(document.body.innerHTML).not.toContain("evil.example")
})

it("says so while AI apps are off", async () => {
  await api("/plugins/mcp", { method: "PUT", body: { enabled: false } })
  await open(`?${SAMPLE_REQUESTS.Claude}`)
  expect(screen.getByText("AI apps are switched off for your team.")).toBeInTheDocument()
})

it("leads to the sign-in first, and back with everything the app sent", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  const query = `?${SAMPLE_REQUESTS.Claude}`
  await expect(open(query)).rejects.toMatchObject({ to: `/auth/login?next=${encodeURIComponent(`/connect${query}`)}` })
})

it("can't be put in a frame of another site, or kept", async () => {
  const rules = await config("phase-development-server").headers!()
  const rule = rules.find((r) => r.source === "/connect")!
  expect(Object.fromEntries(rule.headers.map((h) => [h.key, h.value]))).toEqual({
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
  })
})
