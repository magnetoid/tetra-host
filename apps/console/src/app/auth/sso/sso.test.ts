import { beforeEach, expect, it, vi } from "vitest"

import { ssoProblemText } from "@/lib/sso"

import { GET as login } from "./[slug]/login/route"
import { GET as callback } from "./callback/route"

const held = vi.hoisted(() => new Map<string, string>())
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (held.has(name) ? { value: held.get(name) } : undefined),
    set: (name: string, value: string, { maxAge }: { maxAge: number }) => void (maxAge ? held.set(name, value) : held.delete(name)),
  }),
}))
beforeEach(() => held.clear())

const HEADERS = { Host: "console.example", "X-Forwarded-Proto": "https" }
const SESSION = "tetra_host_console_session"
const backend = (body: unknown, status = 200) => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json(body, { status }))
  vi.stubGlobal("fetch", fetch)
  return fetch
}
const start = (slug = "acme", next = "") =>
  login(new Request(`http://127.0.0.1:8099/auth/sso/acme/login${next && `?next=${encodeURIComponent(next)}`}`, { headers: HEADERS }), { params: Promise.resolve({ slug }) })
const comeBack = (query: string) => callback(new Request(`http://127.0.0.1:8099/auth/sso/callback?${query}`, { headers: HEADERS }))
const to = (answer: Response) => answer.headers.get("Location")

async function started(next?: string) {
  backend({ authorize_url: "https://id.example/authorize?state=signed&client_id=tetra" })
  await start("acme", next)
}

it("goes to the identity provider and back, and signs in", async () => {
  const asked = backend({ authorize_url: "https://id.example/authorize?state=signed" })
  expect(to(await start())).toBe("https://id.example/authorize?state=signed")
  expect(new URL(String(asked.mock.calls[0][0])).searchParams.get("redirect_uri")).toBe("https://console.example/auth/sso/callback")

  const fetch = backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/projects")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual({
    code: "abc", state: "signed", redirect_uri: "https://console.example/auth/sso/callback",
  })
  expect(held.get(SESSION)).toBe("secret-token")
})

it("signs nobody in who didn't start here, or twice", async () => {
  // A link with somebody else's code would sign this browser in to their account.
  const fetch = backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/auth/login?sso=expired")
  await started()
  backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=another"))).toBe("/auth/login?sso=expired")
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/auth/login?sso=expired")
  expect(to(await comeBack(""))).toBe("/auth/login?sso=expired")
  expect(fetch).not.toHaveBeenCalled()
  expect(held.has(SESSION)).toBe(false)
})

it.each([[400, "expired"], [401, "failed"], [403, "not-allowed"], [404, "unavailable"], [409, "other-team"], [502, "failed"]])(
  "says why the backend refused: %i", async (status, problem) => {
    await started()
    backend({ detail: "No." }, status)
    expect(to(await comeBack("code=abc&state=signed"))).toBe(`/auth/login?sso=${problem}`)
    expect(ssoProblemText(problem)).toBeTruthy()
    expect(held.has(SESSION)).toBe(false)
  },
)

it("says so when it was cancelled, isn't set up, or the server is away", async () => {
  expect(to(await comeBack("error=access_denied"))).toBe("/auth/login?sso=cancelled")
  backend({ detail: "Unknown workspace." }, 404)
  expect(to(await start("nobody"))).toBe("/auth/login?sso=unavailable")
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
  expect(to(await start())).toBe("/auth/login?sso=unreachable")
})

const CONNECT = "/connect?client_id=x&state=a%2Bb"

it("remembers where the person was going, once", async () => {
  await started(CONNECT)
  backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe(CONNECT)
  await started()
  backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/projects")
})

it("never leaves this panel", async () => {
  await started("//evil.example/connect")
  backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/projects")
  held.set("tetra_sso_next", "https://evil.example/")
  await started()
  backend({ token: "secret-token" })
  expect(to(await comeBack("code=abc&state=signed"))).toBe("/projects")
})

it("keeps the way open for a password when it doesn't work", async () => {
  const back = (problem: string) => `/auth/login?sso=${problem}&next=${encodeURIComponent(CONNECT)}`
  await started(CONNECT)
  expect(to(await comeBack("error=access_denied"))).toBe(back("cancelled"))
  await started(CONNECT)
  expect(to(await comeBack("code=abc&state=another"))).toBe(back("expired"))
  await started(CONNECT)
  backend({ detail: "No." }, 403)
  expect(to(await comeBack("code=abc&state=signed"))).toBe(back("not-allowed"))
  backend({ detail: "Unknown workspace." }, 404)
  expect(to(await start("nobody", CONNECT))).toBe(back("unavailable"))
})

it("never shows a text from the address", () => {
  for (const code of ["Call this number", "constructor", ["failed"], undefined]) expect(ssoProblemText(code)).toBeNull()
})
