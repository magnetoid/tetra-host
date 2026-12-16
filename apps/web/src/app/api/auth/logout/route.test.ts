import { afterEach, expect, it, vi } from "vitest"

vi.mock("next/headers", () => ({ cookies: async () => ({ delete: vi.fn() }) }))
afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
})

// Behind a proxy the server only knows its internal address, so the answer must not contain one.
it.each(["", "/classic"])("leads to the sign-in of this site (served from '%s')", async (base) => {
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", base)
  const { POST } = await import("./route")
  const answer = await POST()
  expect([answer.status, answer.headers.get("location")]).toEqual([303, "/auth/login"])
})
