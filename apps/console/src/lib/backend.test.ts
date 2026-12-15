import { afterEach, expect, it, vi } from "vitest"

import { callBackend } from "./backend"
import { UnreachableError } from "./errors"

afterEach(() => vi.unstubAllEnvs())

const answerWith = (response: Response) => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(response)
  vi.stubGlobal("fetch", fetch)
  return fetch
}

it("sends the token and the forwarded protocol", async () => {
  vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1/")
  const fetch = answerWith(Response.json([{ key: "mail" }]))
  const answer = await callBackend("/plugins/mail?x=1", { method: "PUT", body: { enabled: true } }, "a-token")
  expect(answer).toEqual({ status: 200, body: [{ key: "mail" }] })
  const [url, init] = fetch.mock.calls[0]
  expect(String(url)).toBe("http://backend.test/api/v1/plugins/mail?x=1")
  expect(init).toMatchObject({ method: "PUT", body: '{"enabled":true}', cache: "no-store" })
  expect(Object.fromEntries(new Headers(init!.headers))).toEqual({
    accept: "application/json",
    authorization: "Bearer a-token",
    "content-type": "application/json",
    "x-forwarded-proto": "https",
  })
})

it("goes to the backend on this machine unless told otherwise", async () => {
  const fetch = answerWith(new Response(null, { status: 204 }))
  expect(await callBackend("/plugins", {})).toEqual({ status: 204, body: null })
  expect(String(fetch.mock.calls[0][0])).toBe("http://127.0.0.1:8088/api/v1/plugins")
})

it.each([new TypeError("fetch failed"), new DOMException("too slow", "TimeoutError")])(
  "turns a network failure into UnreachableError (%s)",
  async (failure) => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(failure))
    await expect(callBackend("/plugins", {})).rejects.toThrow(UnreachableError)
  },
)

it("keeps the status when the answer isn't JSON", async () => {
  answerWith(new Response("<h1>Bad gateway</h1>", { status: 502 }))
  expect(await callBackend("/plugins", {})).toEqual({ status: 502, body: null })
})
