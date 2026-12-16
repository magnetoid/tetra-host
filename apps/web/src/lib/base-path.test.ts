import { readdirSync, readFileSync } from "node:fs"
import path from "node:path"

import { afterEach, expect, it, vi } from "vitest"

afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
})

it("leaves addresses alone when the console has an address of its own", async () => {
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "")
  const { withBase } = await import("./base-path")
  expect(withBase("/api/proxy/apps")).toBe("/api/proxy/apps")
})

it("puts addresses under the part it is served from", async () => {
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "/classic")
  const { withBase } = await import("./base-path")
  expect(withBase("/api/proxy/apps")).toBe("/classic/api/proxy/apps")
})

it("asks its own server for data, also under /classic", async () => {
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "/classic")
  const fetch = vi.fn(async () => Response.json({}))
  vi.stubGlobal("fetch", fetch)
  const { apiFetch } = await import("./client-api")
  await apiFetch("/api/proxy/domains")
  expect(fetch).toHaveBeenCalledWith("/classic/api/proxy/domains", expect.anything())
})

// Next adds the base path to <Link>, the router and redirect(). Everything else has to ask for it.
it("has no fixed address that Next wouldn't complete", () => {
  const src = path.join(__dirname, "..")
  const fixed =
    /[^.\w]fetch\(\s*["'`]\/|EventSource\(\s*["'`]\/|action="\/|<a\s[^>]*href="\/|location\.href = ["'`]\/|\$\{origin\}\/(?!auth\/sso\/)|location\.origin\}\$\{payload|src=\{?["'`]\/|_BASE = "\/|return ["'`]\/api\//g
  const found = readdirSync(src, { recursive: true, encoding: "utf8" })
    .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file))
    .flatMap((file) => (readFileSync(path.join(src, file), "utf8").match(fixed) ?? []).map((text) => `${file}: ${text}`))
  expect(found).toEqual([])
})
