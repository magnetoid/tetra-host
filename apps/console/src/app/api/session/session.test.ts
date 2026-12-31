import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { DELETE, POST } from "./route"

const jar = vi.hoisted(() => ({ get: vi.fn(), set: vi.fn(), delete: vi.fn() }))
const later = vi.hoisted(() => [] as (() => Promise<unknown>)[])
vi.mock("next/server", () => ({ after: (work: () => Promise<unknown>) => later.push(work) }))
vi.mock("next/headers", () => ({ cookies: async () => jar }))

beforeEach(() => {
  vi.resetAllMocks()
  later.length = 0
})
afterEach(() => vi.unstubAllEnvs())

const backend = (body: unknown, status = 200) => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json(body, { status }))
  vi.stubGlobal("fetch", fetch)
  return fetch
}

const signIn = (body: unknown, headers: Record<string, string> = {}) =>
  POST(new Request("http://test/api/session", { method: "POST", body: JSON.stringify(body), headers }))

const CREDENTIALS = { email: "owner@acme.example", password: "a-long-password" }

it("sets the cookie and never returns the token", async () => {
  vi.stubEnv("NODE_ENV", "production")
  const fetch = backend({ token: "secret-token", admin: { email: CREDENTIALS.email } })
  const answer = await signIn(CREDENTIALS)
  expect(answer.status).toBe(204)
  expect(await answer.text()).toBe("")
  expect(jar.set).toHaveBeenCalledWith("tetra_host_console_session", "secret-token", {
    httpOnly: true, sameSite: "lax", secure: true, path: "/", maxAge: 60 * 60 * 12,
  })
  expect(String(fetch.mock.calls[0][0])).toMatch(/\/auth\/login$/)
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual(CREDENTIALS)
})

it("says where the person is, or the backend's limits would count everybody as one", async () => {
  const fetch = backend({ token: "secret-token" })
  await signIn(CREDENTIALS, { "X-Forwarded-For": "203.0.113.7" })
  expect(fetch.mock.calls[0][1].headers).toMatchObject({ "X-Forwarded-For": "203.0.113.7" })
})

it("asks for the code", async () => {
  const fetch = backend({ detail: "2fa_required" }, 401)
  const answer = await signIn(CREDENTIALS)
  expect(answer.status).toBe(401)
  expect(await answer.json()).toEqual({ needsCode: true, detail: "Enter the code from your authenticator app." })
  expect(jar.set).not.toHaveBeenCalled()
  await signIn({ ...CREDENTIALS, code: " 123 456 " })
  expect(JSON.parse(String(fetch.mock.calls[1][1].body))).toEqual({ ...CREDENTIALS, code: "123456" })
})

it.each([[401, "Invalid credentials."], [429, "Too many attempts."]])("keeps the reason of a refusal: %i", async (status, detail) => {
  backend({ detail }, status)
  const answer = await signIn(CREDENTIALS)
  expect(answer.status).toBe(status)
  expect(await answer.json()).toEqual({ detail })
  expect(jar.set).not.toHaveBeenCalled()
})

it("says so when the server is away", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
  const answer = await signIn(CREDENTIALS)
  expect(answer.status).toBe(503)
  expect(await answer.json()).toEqual({ detail: "The server didn't answer. Try again." })
})

it.each([null, {}, { email: "", password: "" }, { email: ["a"], password: {} }])("asks for both when given %j", async (body) => {
  const fetch = backend({})
  const answer = await signIn(body)
  expect(answer.status).toBe(400)
  expect(await answer.json()).toEqual({ detail: "Enter your email and password." })
  expect(fetch).not.toHaveBeenCalled()
})

it("signs out", async () => {
  const answer = await DELETE(new Request("http://test/api/session", { method: "DELETE" }))
  expect(answer.status).toBe(204)
  expect(jar.delete).toHaveBeenCalledWith("tetra_host_console_session")
})

it("tells the backend who signed out and from where, after the answer", async () => {
  jar.get.mockReturnValue({ value: "secret-token" })
  const fetch = backend({ ok: true })
  await DELETE(new Request("http://test/api/session", { method: "DELETE", headers: { "X-Forwarded-For": "203.0.113.7" } }))
  expect(fetch).not.toHaveBeenCalled()
  await later[0]()
  expect(String(fetch.mock.calls[0][0])).toMatch(/\/auth\/logout$/)
  expect(fetch.mock.calls[0][1].headers).toMatchObject({ Authorization: "Bearer secret-token", "X-Forwarded-For": "203.0.113.7" })
})

it("signs out also when the backend is away", async () => {
  jar.get.mockReturnValue({ value: "secret-token" })
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
  expect((await DELETE(new Request("http://test/api/session", { method: "DELETE" }))).status).toBe(204)
  await expect(later[0]()).resolves.toBeUndefined()
})

it("refuses another site", async () => {
  const fetch = backend({ token: "t" })
  const elsewhere = { "Sec-Fetch-Site": "same-site" }
  expect((await signIn(CREDENTIALS, elsewhere)).status).toBe(403)
  expect((await DELETE(new Request("http://test/api/session", { method: "DELETE", headers: elsewhere }))).status).toBe(403)
  expect(fetch).not.toHaveBeenCalled()
  expect(jar.delete).not.toHaveBeenCalled()
})
