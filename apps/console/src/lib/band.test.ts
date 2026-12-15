import { expect, it } from "vitest"

import { failed, now, ready } from "@/test/deployments"

import { buildBand } from "./band"

const near = (value: number) => expect.closeTo(value, 1)

it("gives each version the time it was live", () => {
  expect(buildBand([ready("b", 5), ready("a", 20)], now).blocks).toEqual([
    { ids: ["a"], startPct: near(33.3), widthPct: near(50), live: false },
    { ids: ["b"], startPct: near(83.3), widthPct: near(16.7), live: true },
  ])
})

it("cuts a version that went live before the window", () => {
  expect(buildBand([ready("a", 90)], now).blocks).toEqual([{ ids: ["a"], startPct: 0, widthPct: 100, live: true }])
})

it("leaves out a version that was replaced before the window", () => {
  expect(buildBand([ready("old", 90), ready("a", 60)], now).blocks.map((b) => b.ids)).toEqual([["a"]])
})

it("marks a failure without splitting the version", () => {
  const band = buildBand([ready("a", 40), failed("x", 10), failed("old", 45)], now)
  expect(band.blocks).toHaveLength(1)
  expect(band.failures).toEqual([{ id: "x", atPct: near(66.7) }])
})

it("leaves out cancelled and running deployments", () => {
  const band = buildBand(
    [ready("c", 1, { status: "cancelled", liveAt: null }), ready("r", 0, { status: "building", liveAt: null })], now,
  )
  expect(band).toEqual({ blocks: [], failures: [] })
})

it("joins 40 versions made in one hour into one block", () => {
  const many = Array.from({ length: 40 }, (_, i) => ready(`v${i}`, 10 - i / (40 * 24)))
  const { blocks } = buildBand([...many, ready("first", 25), ready("last", 5)], now)
  const past = blocks.filter((b) => !b.live)
  expect(past.length).toBeLessThanOrEqual(2)
  for (const block of past) expect(block.widthPct).toBeGreaterThanOrEqual(1)
  const ids = blocks.flatMap((b) => b.ids)
  expect(ids).toHaveLength(42)
  expect(new Set(ids).size).toBe(42)
})

it("joins a thin version to the one before it", () => {
  const { blocks } = buildBand([ready("a", 20), ready("thin", 10.1), ready("b", 10)], now)
  expect(blocks.map((b) => [b.ids, b.live])).toEqual([[["a", "thin"], false], [["b"], true]])
  expect(blocks[0].widthPct).toBeCloseTo(33.3, 1)
})

it("never joins the live version", () => {
  const { blocks } = buildBand([ready("a", 0.02), ready("b", 0.01)], now)
  expect(blocks.map((b) => [b.ids, b.live])).toEqual([[["a"], false], [["b"], true]])
})

it("is empty without deployments", () => {
  expect(buildBand([], now)).toEqual({ blocks: [], failures: [] })
})
