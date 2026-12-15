import { expect, it } from "vitest"

import { PLACES, segmentOf } from "@/contract/plugins"

import { MANIFESTS } from "./manifests"

const allItems = MANIFESTS.flatMap((m) =>
  PLACES.flatMap((place) => (m.contributes[place] ?? []).map((item) => ({ key: m.key, place, item }))),
)

it("lets only core, domains and usage add to the main menu", () => {
  const keys = MANIFESTS.filter((m) => m.contributes.menu?.length).map((m) => m.key)
  expect(keys.sort()).toEqual(["core", "domains", "usage"])
})

it("prefixes every id with its plugin key", () => {
  expect(allItems.filter(({ key, item }) => !item.id.startsWith(`${key}.`))).toEqual([])
})

it("never repeats an address segment within one place", () => {
  for (const place of PLACES) {
    const segments = allItems.filter((x) => x.place === place).map((x) => segmentOf(x.item))
    expect(new Set(segments).size, place).toBe(segments.length)
  }
})

it("requires only plugins that exist", () => {
  const keys = new Set(MANIFESTS.map((m) => m.key))
  expect(MANIFESTS.flatMap((m) => m.requires).filter((key) => !keys.has(key))).toEqual([])
})
