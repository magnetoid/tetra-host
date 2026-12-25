import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { api, send, sendText } from "./api-server"
import { ApiError } from "./errors"

const jar = vi.hoisted(() => ({ token: undefined as string | undefined, path: undefined as string | undefined }))
vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "tetra_host_console_session" && jar.token ? { value: jar.token } : undefined) }),
  headers: async () => new Headers({ "x-forwarded-for": "203.0.113.7", ...(jar.path && { "x-tetra-path": jar.path }) }),
}))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  jar.token = "a-token"
  jar.path = "/settings/plugins"
})
afterEach(() => vi.unstubAllEnvs())

const expired = () => vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Invalid session token." }, { status: 401 })))

it("turns an error answer into ApiError with the reason", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  const error = await api("/console/projects/nope").catch((e: unknown) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect(error).toMatchObject({ status: 404, message: "Project not found." })
})

it("uses the backend when sample data is off", async () => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json([]))
  vi.stubGlobal("fetch", fetch)
  expect(await api("/plugins")).toEqual([])
  expect(new Headers(fetch.mock.calls[0][1].headers).get("authorization")).toBe("Bearer a-token")
})

it("says where the person is with every call", async () => {
  const fetch = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => Response.json([]))
  vi.stubGlobal("fetch", fetch)
  await send("/account/password", { method: "POST", body: {} })
  await sendText("/admin/audit.csv")
  expect(fetch.mock.calls.map(([, init]) => new Headers(init.headers).get("x-forwarded-for"))).toEqual(["203.0.113.7", "203.0.113.7"])
})

it("explains an answer that isn't JSON in plain words", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("<h1>Bad gateway</h1>", { status: 502 })))
  await expect(api("/plugins")).rejects.toMatchObject({ status: 502, message: "Something went wrong. Try again." })
})

it("sends an expired session to sign in, and back", async () => {
  expired()
  await expect(api("/plugins")).rejects.toThrow("Redirected to /auth/login?next=%2Fsettings%2Fplugins")
})

it("asks for a sign-in without calling the backend when there is no session", async () => {
  const fetch = vi.fn()
  vi.stubGlobal("fetch", fetch)
  jar.token = undefined
  jar.path = undefined
  await expect(api("/plugins")).rejects.toThrow("Redirected to /auth/login?next=%2Fprojects")
  expect(fetch).not.toHaveBeenCalled()
})

it("passes a 401 on from a route handler", async () => {
  expired()
  await expect(send("/plugins")).rejects.toMatchObject({ status: 401, message: "Invalid session token." })
})

it("asks the real backend for every plugin's screens in a project", async () => {
  const fetch = vi.fn(async () => Response.json({}))
  vi.stubGlobal("fetch", fetch)
  for (const path of ["cards/uptime", "cards/storage", "uptime", "cron-jobs", "storage", "ai-access"]) {
    expect(await api(`/console/projects/shop/${path}`)).toEqual({})
  }
  expect(fetch).toHaveBeenCalledTimes(6)
})
