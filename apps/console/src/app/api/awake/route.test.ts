import { beforeEach, expect, it, vi } from "vitest"

import { GET } from "./route"

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1")
})

it("answers for the backend too", async () => {
  const fetched = vi.fn<typeof globalThis.fetch>(async () => Response.json({ ok: true }))
  vi.stubGlobal("fetch", fetched)
  expect((await GET()).status).toBe(200)
  expect(String(fetched.mock.calls[0]![0])).toBe("http://backend.test/health")
  vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 502 })))
  expect((await GET()).status).toBe(503)
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("refused"))))
  expect((await GET()).status).toBe(503)
})
