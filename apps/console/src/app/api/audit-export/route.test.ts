import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { resetSampleStore } from "@/lib/api-server"

import { GET } from "./route"

const token = vi.hoisted(() => ({ value: undefined as string | undefined }))
vi.mock("next/headers", () => ({ headers: async () => new Headers({ "X-Forwarded-For": "203.0.113.7" }) }))
vi.mock("@/lib/session", () => ({ readToken: async () => token.value }))

beforeEach(() => {
  token.value = undefined
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const ask = (query = "") => GET(new Request(`http://console.test/api/audit-export${query}`))

it("gives the sample's log as a file, filtered", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  const answer = await ask("?actor=ada")
  expect(answer.status).toBe(200)
  expect(answer.headers.get("Content-Type")).toBe("text/csv; charset=utf-8")
  expect(answer.headers.get("Content-Disposition")).toBe('attachment; filename="audit-log.csv"')
  const [header, ...lines] = (await answer.text()).trim().split("\r\n")
  expect(header).toBe("created_at,actor_email,action,target,details,team")
  expect(lines.length).toBeGreaterThan(0)
  expect(lines.every((line) => line.includes("ada@northlight.example"))).toBe(true)
})

it("holds no formulas, like the backend's file", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  const { send } = await import("@/lib/api-server")
  await send("/console/team", { method: "PATCH", body: { name: "=1+1" } })
  expect(await (await ask()).text()).toContain(",'=1+1\r\n")
})

it("passes only the filter on to the backend, as the person signed in", async () => {
  token.value = "a-token"
  vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1")
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response("created_at\r\n"))
  vi.stubGlobal("fetch", fetch)
  const answer = await ask("?action=tenant.approve&actor=&account=harbor&limit=9")
  expect(await answer.text()).toBe("created_at\r\n")
  const [url, init] = fetch.mock.calls[0]
  expect(String(url)).toBe("http://backend.test/api/v1/audit/export.csv?action=tenant.approve&account=harbor")
  expect(new Headers(init!.headers).get("Authorization")).toBe("Bearer a-token")
  expect(new Headers(init!.headers).get("Accept")).toBe("text/csv")
  expect(new Headers(init!.headers).get("X-Forwarded-For")).toBe("203.0.113.7")
})

it("keeps a refusal, and says so when nobody is signed in or the backend is silent", async () => {
  expect((await ask()).status).toBe(401)
  token.value = "a-token"
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ detail: "Platform admin only." }, { status: 403 })))
  const refused = await ask()
  expect(refused.status).toBe(403)
  expect(await refused.json()).toEqual({ detail: "Platform admin only." })
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
  expect((await ask()).status).toBe(503)
})
