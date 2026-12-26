import { afterEach, expect, it, vi } from "vitest"

import { PLACES } from "@/contract/plugins"
import { MANIFESTS } from "@/sample/manifests"

import { screenFor } from "./registry"

afterEach(() => vi.restoreAllMocks())

it("has a screen for everything a plugin declares", () => {
  vi.spyOn(console, "error").mockImplementation(() => {})
  const missing = MANIFESTS.flatMap((m) =>
    PLACES.flatMap((place) =>
      m.contributes[place].filter((item) => !screenFor(place, item.id)).map((item) => `${place} ${item.id}`),
    ),
  )
  expect(missing).toEqual([])
})

it("knows for every kind of service what to read and how it becomes rows", () => {
  const items = MANIFESTS.flatMap((m) => m.contributes.overview_services)
  expect(items.length).toBeGreaterThan(2)
  for (const { id } of items) {
    expect(screenFor("overview_services", id)).toMatchObject({
      path: expect.any(Function), rows: expect.any(Function), none: expect.any(Function), onMap: id !== "domains.dns",
    })
  }
})

it("finds a service's page by the segment of its address", () => {
  expect(screenFor("service_pages", "databases.databases")).toBeDefined()
})

it.each(["demo.unknown", "core.unknown", "core.toString"])("leaves out %s and reports it", (id) => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {})
  expect(screenFor("menu", id)).toBeUndefined()
  expect(log).toHaveBeenCalledOnce()
  expect(log.mock.calls[0][0]).toContain(id)
})
