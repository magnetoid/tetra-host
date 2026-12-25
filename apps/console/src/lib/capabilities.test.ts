import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { Capabilities } from "@/contract/plugins"
import { MANIFESTS } from "@/sample/manifests"
import { resolveItems } from "@/sample/resolve"

import { findItem, getCapabilities } from "./capabilities"

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }), headers: async () => new Headers() }))

const capabilities = { items: resolveItems(MANIFESTS, new Set(["analytics"]), "owner") } as Capabilities

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", ""))
afterEach(() => vi.unstubAllEnvs())

it("finds an item by the last part of its address", () => {
  expect(findItem(capabilities, "app_settings", "health-check")?.label).toBe("Health check")
})

it("finds nothing for a plugin that is off", () => {
  expect(findItem(capabilities, "menu", "analytics")).toBeUndefined()
})

it("leaves out an item that has no screen", async () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {})
  const unknown = { ...capabilities.items.menu[0], id: "domains.new-thing", label: "New thing" }
  const answer = { ...capabilities, items: { ...capabilities.items, menu: [unknown, ...capabilities.items.menu] } }
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(answer)))
  expect((await getCapabilities()).items).toEqual(capabilities.items)
  expect(log).toHaveBeenCalledOnce()
  expect(log.mock.calls[0][0]).toContain("domains.new-thing")
})
