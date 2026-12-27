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
  expect(band.failures).toEqual([{ ids: ["x"], atPct: near(66.7) }])
})

it("shows a version that failed after it took over as one that was live", () => {
  const band = buildBand([failed("x", 5, { liveAt: ready("x", 5).liveAt }), ready("a", 20)], now)
  expect(band.blocks.map((b) => [b.ids, b.live])).toEqual([[["a"], false], [["x"], true]])
  expect(band.failures).toEqual([])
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
  expect(blocks.map((b) => b.ids.length)).toEqual([1, 39, 1, 1])
  const ids = blocks.flatMap((b) => b.ids)
  expect(ids).toHaveLength(42)
  expect(new Set(ids).size).toBe(42)
})

/** Blocks side by side up to today, each wide enough to click. */
function expectClickable({ blocks, failures }: ReturnType<typeof buildBand>) {
  for (const [i, b] of blocks.entries()) {
    expect(b.startPct).toBeGreaterThanOrEqual(0)
    expect(b.widthPct).toBeGreaterThanOrEqual(2.499)
    expect(b.startPct + b.widthPct).toBeCloseTo(blocks[i + 1]?.startPct ?? 100, 5)
  }
  for (const [i, f] of failures.entries()) {
    expect(f.atPct).toBeLessThanOrEqual(97.5)
    if (i > 0) expect(f.atPct - failures[i - 1].atPct).toBeGreaterThanOrEqual(2.499)
  }
}

it("keeps a version that was long live apart from a short one after it", () => {
  const band = buildBand([ready("a", 20), ready("thin", 10.1), ready("b", 10)], now)
  expect(band.blocks.map((b) => [b.ids, b.live])).toEqual([[["a"], false], [["thin"], false], [["b"], true]])
  expectClickable(band)
})

it("leaves room to click everything in a project's first hour", () => {
  const band = buildBand([ready("a", 0.02), ready("b", 0.015), ready("c", 0.01)], now)
  expect(band.blocks.map((b) => b.ids)).toEqual([["a", "b"], ["c"]])
  expectClickable(band)
})

it("leaves room at the start of the window too", () => {
  const band = buildBand([ready("a", 40), ready("b", 29.6), ready("c", 29.2), ready("d", 28.8)], now)
  expect(band.blocks).toHaveLength(4)
  expectClickable(band)
})

it("joins neighbours when there are more versions than fit", () => {
  const twiceADay = Array.from({ length: 30 }, (_, i) => [ready(`l${i}`, 30 - i), ready(`s${i}`, 29.1 - i)]).flat()
  const band = buildBand(twiceADay, now)
  expect(band.blocks.length).toBeGreaterThan(20)
  expect(band.blocks.flatMap((b) => b.ids)).toHaveLength(60)
  expectClickable(band)
})

it("joins failures that are close together", () => {
  const band = buildBand([ready("a", 20), failed("x", 10), ...[0.02, 0.015, 0.01, 0.005].map((d, i) => failed(`f${i}`, d))], now)
  expect(band.failures.map((f) => f.ids)).toEqual([["x"], ["f0", "f1", "f2", "f3"]])
  expectClickable(band)
})

it("never joins the live version", () => {
  const { blocks } = buildBand([ready("a", 0.02), ready("b", 0.01)], now)
  expect(blocks.map((b) => [b.ids, b.live])).toEqual([[["a"], false], [["b"], true]])
})

it("is empty without deployments", () => {
  expect(buildBand([], now)).toEqual({ blocks: [], failures: [] })
})
