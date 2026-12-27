import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { POST as forgot } from "./forgot/route"
import { POST as reset } from "./reset/route"

const answers = (response: () => Response) => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => response())
  vi.stubGlobal("fetch", fetch)
  return fetch
}
const asked = (path: string, body: object, headers: Record<string, string> = {}) =>
  new Request(`http://console.test${path}`, { method: "POST", body: JSON.stringify(body), headers })

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", ""))
afterEach(() => (vi.unstubAllEnvs(), vi.unstubAllGlobals()))

it("refuses other sites", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  const elsewhere = { "Sec-Fetch-Site": "cross-site" }
  expect((await forgot(asked("/api/session/forgot", { email: "olive@harbor.example" }, elsewhere))).status).toBe(403)
  expect((await reset(asked("/api/session/reset", { token: "t", password: "a-brand-new-password" }, elsewhere))).status).toBe(403)
  expect(fetch).not.toHaveBeenCalled()
})

it("passes the address and where the visitor is on to the backend", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  const answer = await forgot(asked("/api/session/forgot", { email: " olive@harbor.example " }, { "X-Forwarded-For": "203.0.113.7" }))
  expect([answer.status, await answer.json()]).toEqual([200, { ok: true }])
  const [url, init] = fetch.mock.calls[0]
  expect(String(url)).toMatch(/\/auth\/forgot$/)
  expect(JSON.parse(String(init.body))).toEqual({ email: "olive@harbor.example" })
  expect((init.headers as Record<string, string>)["X-Forwarded-For"]).toBe("203.0.113.7")
})

it.each([404, 422, 429])("answers the same whatever the backend says below 500: %s", async (status) => {
  answers(() => Response.json({ detail: "No." }, { status }))
  const answer = await forgot(asked("/api/session/forgot", { email: "olive@harbor.example" }))
  expect([answer.status, await answer.json()]).toEqual([200, { ok: true }])
})

it("asks nothing of the backend for what is no address", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  const answer = await forgot(asked("/api/session/forgot", { email: "olive" }))
  expect([answer.status, (await answer.json()).detail]).toEqual([400, "Enter your email address."])
  expect(fetch).not.toHaveBeenCalled()
})

it("says so when the backend is down", async () => {
  answers(() => Response.json({ detail: "Down" }, { status: 502 }))
  expect((await forgot(asked("/api/session/forgot", { email: "olive@harbor.example" }))).status).toBe(503)
  vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("fetch failed") }))
  expect((await forgot(asked("/api/session/forgot", { email: "olive@harbor.example" }))).status).toBe(503)
  expect((await reset(asked("/api/session/reset", { token: "t", password: "a-brand-new-password" }))).status).toBe(503)
})

it("sets a new password with the link's token", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  const answer = await reset(asked("/api/session/reset", { token: "tok-123", password: "a-brand-new-password" }, { "X-Forwarded-For": "203.0.113.7" }))
  expect([answer.status, await answer.json()]).toEqual([200, { ok: true }])
  const [url, init] = fetch.mock.calls[0]
  expect(String(url)).toMatch(/\/auth\/reset$/)
  expect(JSON.parse(String(init.body))).toEqual({ token: "tok-123", password: "a-brand-new-password" })
  expect((init.headers as Record<string, string>)["X-Forwarded-For"]).toBe("203.0.113.7")
})

it("passes on why a new password wasn't set", async () => {
  answers(() => Response.json({ detail: "This link doesn't work any more. Ask for a new one." }, { status: 400 }))
  const answer = await reset(asked("/api/session/reset", { token: "tok-123", password: "a-brand-new-password" }))
  expect([answer.status, (await answer.json()).detail]).toEqual([400, "This link doesn't work any more. Ask for a new one."])
})

it("asks nothing of the backend without a token or with a short password", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  expect((await reset(asked("/api/session/reset", { token: "", password: "a-brand-new-password" }))).status).toBe(400)
  const short = await reset(asked("/api/session/reset", { token: "tok-123", password: "short" }))
  expect([short.status, (await short.json()).detail]).toEqual([400, "Use at least 10 characters for the password."])
  expect(fetch).not.toHaveBeenCalled()
})
