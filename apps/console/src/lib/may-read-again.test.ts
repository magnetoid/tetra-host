import { afterEach, beforeEach, expect, it, vi } from "vitest"

vi.unmock("@/lib/may-read-again")

let ask: typeof import("./may-read-again").mayReadAgain
const answer = (build: string, status = 200) => vi.stubGlobal("fetch", vi.fn(async () => Response.json({ build }, { status })))
beforeEach(async () => {
  vi.resetModules()
  ask = (await import("./may-read-again")).mayReadAgain
})
afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ""
})

it("says no while the panel or the network is away", async () => {
  answer("a")
  expect(await ask()).toBe(true)
  answer("a", 503)
  expect(await ask()).toBe(false)
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))))
  expect(await ask()).toBe(false)
  answer("a")
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(false)
  expect(await ask()).toBe(false)
  expect(fetch).not.toHaveBeenCalled()
})

it("waits with a new version of the console, which loads the whole page, until nothing is typed or open", async () => {
  answer("a")
  await ask()
  document.body.innerHTML = `<input value="web">`
  expect(await ask()).toBe(true)
  answer("b")
  expect(await ask()).toBe(false)
  document.body.innerHTML = `<div role="alertdialog"></div>`
  expect(await ask()).toBe(false)
  document.body.innerHTML = `<input readonly value="postgres://"><input>`
  expect(await ask()).toBe(true)
})
