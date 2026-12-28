import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { DELETE, GET, POST } from "./[...path]/route"

const jar = vi.hoisted(() => ({ get: () => ({ value: "a-token" }), set: vi.fn() }))
vi.mock("next/headers", () => ({ cookies: async () => jar, headers: async () => new Headers() }))

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", "1"))
afterEach(() => vi.unstubAllEnvs())

const send = (handler: typeof GET, method: string, path: string) =>
  handler(new Request(`http://test/api/proxy/${path}`, { method }), {
    params: Promise.resolve({ path: path.split("?")[0].split("/") }),
  })

it("passes the query on and the answer back", async () => {
  const answer = await send(GET, "GET", "console/projects/harbor-cafe?env=new-menu")
  expect(answer.status).toBe(200)
  expect(await answer.json()).toMatchObject({ environment: { slug: "new-menu" } })
})

it("keeps the status and the whole body of a refusal", async () => {
  const answer = await send(DELETE, "DELETE", "console/projects/harbor-cafe")
  expect(answer.status).toBe(409)
  expect(await answer.json()).toMatchObject({ left: ["web", "database"] })
})

it("answers 204 without a body", async () => {
  const answer = await send(DELETE, "DELETE", "console/projects/spring-campaign")
  expect(answer.status).toBe(204)
  expect(await answer.text()).toBe("")
})

describe("with a real backend", () => {
  beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", ""))

  it.each([
    [GET, "GET", "console/imports"],
    [GET, "GET", "console/imports/r1"],
    [POST, "POST", "console/imports/r1/services/web/restart"],
  ] as const)("forwards the authenticated importer request (%s %s %s)", async (handler, method, path) => {
    vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1")
    const fetch = vi.fn().mockResolvedValue(Response.json({ ok: true }))
    vi.stubGlobal("fetch", fetch)
    expect((await send(handler, method, path)).status).toBe(200)
    expect(fetch).toHaveBeenCalledWith(new URL(`http://backend.test/api/v1/${path}`), expect.objectContaining({
      method,
      headers: expect.objectContaining({ Authorization: "Bearer a-token" }),
    }))
  })

  it("answers 503 when the server is away", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
    const answer = await send(GET, "GET", "plugins")
    expect(answer.status).toBe(503)
    expect(await answer.json()).toEqual({ detail: "The server didn't answer. Try again.", code: "no_answer" })
  })

  it("passes a 401 on, so the browser can lead to the sign-in", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Invalid session token." }, { status: 401 })))
    expect((await send(GET, "GET", "plugins")).status).toBe(401)
  })

  it("stays signed in after a new password, which ends every sign-in, and keeps the new token to itself", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ ok: true, token: "a-new-token" })))
    const answer = await send(POST, "POST", "account/password")
    expect(answer.status).toBe(200)
    expect(await answer.json()).toEqual({ ok: true })
    expect(jar.set).toHaveBeenCalledWith("tetra_host_console_session", "a-new-token", expect.objectContaining({ httpOnly: true }))
  })

  it("refuses a change from another site", async () => {
    const fetch = vi.fn()
    vi.stubGlobal("fetch", fetch)
    // What a form on a customer's app at a sibling address can send without asking the browser first.
    for (const site of ["same-site", "cross-site"]) {
      const request = new Request("http://test/api/proxy/plugins/mail", {
        method: "POST", body: "{}", headers: { "Content-Type": "text/plain", "Sec-Fetch-Site": site },
      })
      const answer = await POST(request, { params: Promise.resolve({ path: ["plugins", "mail"] }) })
      expect(answer.status).toBe(403)
    }
    expect(fetch).not.toHaveBeenCalled()
  })

  it.each([[["..", "graphql"]], [["plugins", ".", "x"]], [["plugins", "..", "..", "ready"]]])(
    "refuses to leave the API: %j",
    async (path) => {
      const fetch = vi.fn()
      vi.stubGlobal("fetch", fetch)
      const answer = await GET(new Request("http://test/api/proxy/x"), { params: Promise.resolve({ path }) })
      expect(answer.status).toBe(400)
      expect(fetch).not.toHaveBeenCalled()
    },
  )
})
