import { beforeEach, expect, it, vi } from "vitest"

import { POST as proxied } from "../proxy/[...path]/route"
import { POST as invite } from "./accept-invite/route"
import { POST as login } from "./login/route"
import { POST as register } from "./register/route"

vi.mock("next/headers", () => ({ cookies: async () => ({ set: vi.fn(), get: () => ({ value: "a-token" }) }) }))
beforeEach(() => vi.unstubAllGlobals())

const backend = (body: unknown, status = 200) => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json(body, { status }))
  vi.stubGlobal("fetch", fetch)
  return fetch
}
const FIELDS = { email: "olive@acme.example", password: "a-long-password", org_name: "Acme", token: "t", full_name: "Olive" }
const request = () =>
  new Request("http://test/api", {
    method: "POST",
    body: JSON.stringify(FIELDS),
    headers: { "X-Forwarded-For": "203.0.113.7", "Sec-Fetch-Site": "same-origin" },
  })

// The backend counts wrong passwords by address, and would take everybody for this server.
it.each([
  ["signing in", login],
  ["a new team", register],
  ["an invitation", invite],
  ["a signed-in call", (r: Request) => proxied(r, { params: Promise.resolve({ path: ["account", "password"] }) })],
] as const)("says where the person is: %s", async (_, post) => {
  const fetch = backend({ token: "secret-token", admin: {} })
  await post(request())
  expect(new Headers(fetch.mock.calls[0][1].headers).get("X-Forwarded-For")).toBe("203.0.113.7")
})

it("says when there were too many attempts", async () => {
  backend({ detail: "Too many attempts. Try again in 5 minutes." }, 429)
  const answer = await login(request())
  expect([answer.status, await answer.json()]).toEqual([429, { error: "Too many attempts. Try again in 5 minutes." }])
})
