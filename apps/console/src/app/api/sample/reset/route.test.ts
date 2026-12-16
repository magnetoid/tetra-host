import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { api } from "@/lib/api-server"

import { POST } from "./route"

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", "1"))
afterEach(() => vi.unstubAllEnvs())

const reset = (query = "") => new Request(`http://localhost/api/sample/reset${query}`, { method: "POST" })
const general = "/console/projects/harbor-cafe/settings/general"

it("puts the sample data back", async () => {
  await api(general, { method: "PATCH", body: { name: "Changed" } })
  expect((await POST(reset())).status).toBe(204)
  expect(await api(general)).toEqual({ name: "Harbor Cafe", mainApp: "web" })
})

it("adds the hard case only when asked", async () => {
  await POST(reset("?hard-case"))
  expect(await api("/console/projects")).toHaveLength(6)
  await POST(reset())
  expect(await api("/console/projects")).toHaveLength(5)
})

it("doesn't exist without sample data", async () => {
  await api(general, { method: "PATCH", body: { name: "Changed" } })
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  expect((await POST(reset())).status).toBe(404)
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  expect(await api(general)).toEqual({ name: "Changed", mainApp: "web" })
})
