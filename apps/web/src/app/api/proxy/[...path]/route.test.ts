import { afterEach, expect, it, vi } from "vitest"

import { DELETE, GET, POST } from "./route"

const jar = vi.hoisted(() => ({ get: () => ({ value: "a-token" }), set: vi.fn() }))
vi.mock("next/headers", () => ({ cookies: async () => jar }))
afterEach(() => vi.unstubAllGlobals())

const context = { params: Promise.resolve({ path: ["apps", "shop", "stop"] }) }
const request = (method: string, site: string) =>
  new Request("http://127.0.0.1:8097/api/proxy/apps/shop/stop", { method, headers: { "Sec-Fetch-Site": site } })

// Customers' apps can live on sibling addresses, and the browser sends the session cookie along.
it.each([["POST", POST], ["DELETE", DELETE]] as const)("takes a %s from this site only", async (method, handler) => {
  const fetch = vi.fn(async () => Response.json({}))
  vi.stubGlobal("fetch", fetch)
  expect((await handler(request(method, "same-site"), context)).status).toBe(403)
  expect(fetch).not.toHaveBeenCalled()
  expect((await handler(request(method, "same-origin"), context)).status).toBe(200)
})

it("lets a link to a download through", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({})))
  expect((await GET(request("GET", "none"), context)).status).toBe(200)
})

it("stays signed in after a new password, which ends every sign-in, and keeps the new token to itself", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ ok: true, token: "a-new-token" })))
  const answer = await POST(request("POST", "same-origin"), {
    params: Promise.resolve({ path: ["account", "password"] }),
  })
  expect(answer.status).toBe(200)
  expect(await answer.json()).toEqual({ ok: true })
  expect(jar.set).toHaveBeenCalledWith(
    "tetra_host_console_session", "a-new-token", expect.objectContaining({ httpOnly: true }),
  )
})
