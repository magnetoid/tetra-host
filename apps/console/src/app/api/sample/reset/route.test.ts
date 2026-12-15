import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { api } from "@/lib/api-server"

import { POST } from "./route"

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", "1"))
afterEach(() => vi.unstubAllEnvs())

const general = "/console/projects/harbor-cafe/settings/general"

it("puts the sample data back", async () => {
  await api(general, { method: "PATCH", body: { name: "Changed" } })
  expect((await POST()).status).toBe(204)
  expect(await api(general)).toEqual({ name: "Harbor Cafe" })
})

it("doesn't exist without sample data", async () => {
  await api(general, { method: "PATCH", body: { name: "Changed" } })
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  expect((await POST()).status).toBe(404)
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  expect(await api(general)).toEqual({ name: "Changed" })
})
