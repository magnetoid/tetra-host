import { beforeEach, expect, it, vi } from "vitest"

import { POST as invite } from "./invite/route"
import { POST as register } from "./register/route"

const jar = vi.hoisted(() => ({ set: vi.fn() }))
vi.mock("next/headers", () => ({ cookies: async () => jar }))
beforeEach(() => vi.clearAllMocks())

const backend = (body: unknown, status = 200) => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json(body, { status }))
  vi.stubGlobal("fetch", fetch)
  return fetch
}
const send = (to: typeof invite, body: unknown, headers: Record<string, string> = {}) =>
  to(new Request("http://test/", { method: "POST", body: JSON.stringify(body), headers }))

const TEAM = { org_name: "Acme", email: "olive@acme.example", password: "a-long-password" }
const INVITED = { token: "from-the-link", full_name: "Max", password: "a-long-password" }

it("makes a team and signs its owner in, saying where they are", async () => {
  const fetch = backend({ token: "secret-token" })
  const answer = await send(register, { ...TEAM, role: "platform_admin" }, { "X-Forwarded-For": "203.0.113.7" })
  expect([answer.status, await answer.text()]).toEqual([204, ""])
  expect(jar.set).toHaveBeenCalledWith("tetra_host_console_session", "secret-token", expect.objectContaining({ httpOnly: true }))
  const [url, init] = fetch.mock.calls[0]
  expect(String(url)).toMatch(/\/auth\/signup$/)
  expect(JSON.parse(String(init.body))).toEqual(TEAM)
  // Otherwise the backend's limits would count everybody as one.
  expect(init.headers).toMatchObject({ "X-Forwarded-For": "203.0.113.7" })
})

it("doesn't sign in when the backend gives no session, as for an email that is known", async () => {
  backend({ token: "" })
  const answer = await send(register, TEAM)
  expect(answer.status).toBe(409)
  expect(await answer.json()).toEqual({ detail: "We couldn't sign you in. If you already have an account, sign in with it." })
  expect(jar.set).not.toHaveBeenCalled()
})

it("accepts an invitation", async () => {
  const fetch = backend({ token: "secret-token" })
  expect((await send(invite, INVITED, { "X-Forwarded-For": "203.0.113.7" })).status).toBe(204)
  expect(String(fetch.mock.calls[0][0])).toMatch(/\/auth\/accept-invite$/)
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual(INVITED)
  expect(fetch.mock.calls[0][1].headers).toMatchObject({ "X-Forwarded-For": "203.0.113.7" })
})

it("keeps the reason of a refusal", async () => {
  backend({ detail: "An account already exists for this email." }, 409)
  const answer = await send(invite, INVITED)
  expect([answer.status, await answer.json()]).toEqual([409, { detail: "An account already exists for this email." }])
})

it.each([
  [register, { ...TEAM, org_name: "  " }], [register, { ...TEAM, email: "olive" }], [register, { ...TEAM, password: "short" }],
  [register, null], [invite, { ...INVITED, token: "" }], [invite, { ...INVITED, full_name: " " }], [invite, { ...INVITED, password: "short" }],
])("asks for what is missing before asking the backend", async (to, body) => {
  const fetch = backend({ token: "secret-token" })
  expect((await send(to, body)).status).toBe(400)
  expect(fetch).not.toHaveBeenCalled()
})

it.each([register, invite])("refuses other sites", async (to) => {
  const fetch = backend({ token: "secret-token" })
  expect((await send(to, { ...TEAM, ...INVITED }, { "Sec-Fetch-Site": "same-site" })).status).toBe(403)
  expect(fetch).not.toHaveBeenCalled()
})
