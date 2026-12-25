import { expect, it } from "vitest"

import { arrange, GAP, inSight, nearest, place, WIDTH, type Box } from "./map-arrange"

const card = (id: string, height = 96) => ({ id, height })
const cards = (...ids: string[]) => ids.map((id) => card(id))
const at = (found: Map<string, { x: number; y: number }>) => Object.fromEntries([...found].map(([id, { x, y }]) => [id, [x, y]]))
const tooClose = (a: Box, b: Box) =>
  a.x < b.x + b.width + GAP && b.x < a.x + a.width + GAP && a.y < b.y + b.height + GAP && b.y < a.y + a.height + GAP

it("puts what is used to the right of what uses it, by the longest way", () => {
  const arrows = [{ source: "web", target: "db" }, { source: "web", target: "api" }, { source: "api", target: "db" }]
  expect(at(arrange(cards("web", "worker", "db", "api"), arrows))).toEqual({ web: [0, 0], worker: [0, 140], api: [380, 0], db: [760, 0] })
})

it("leaves room for a tall card", () => {
  expect(at(arrange([card("a", 160), card("b")], []))).toEqual({ a: [0, 0], b: [0, 200] })
})

it("goes on in another column after eight", () => {
  const found = at(arrange(cards(..."abcdefghij"), [{ source: "a", target: "j" }]))
  expect([found.h, found.i, found.j]).toEqual([[0, 980], [380, 0], [760, 0]])
})

it("ends when services use each other", () => {
  const found = arrange(cards("a", "b", "c"), [{ source: "a", target: "b" }, { source: "b", target: "a" }, { source: "c", target: "c" }])
  expect(found.size).toBe(3)
})

it("passes over an arrow to a card that isn't there", () => {
  expect(at(arrange(cards("a"), [{ source: "a", target: "gone" }, { source: "gone", target: "a" }]))).toEqual({ a: [0, 0] })
})

it("keeps saved places and puts a new card below what it belongs beside", () => {
  const saved = new Map([["web", { x: 500, y: 60 }], ["db", { x: -200, y: 60 }]])
  const boxes = place(cards("web", "db", "cache"), [{ source: "web", target: "cache" }], saved)
  const cache = boxes.find((b) => b.id === "cache")!
  expect(boxes.filter((b) => b.id !== "cache").map((b) => [b.id, b.x, b.y])).toEqual([["db", -200, 60], ["web", 500, 60]])
  expect([cache.x % 20, cache.y % 20]).toEqual([0, 0])
  expect(cache.y).toBeGreaterThanOrEqual(60 + 96 + GAP)
  expect(Math.abs(cache.x - 500)).toBeLessThan(WIDTH + GAP)
})

it("is in the order of reading", () => {
  const saved = new Map([["a", { x: 400, y: 0 }], ["b", { x: 0, y: 200 }], ["c", { x: 0, y: 0 }]])
  expect(place(cards("a", "b", "c"), [], saved).map((b) => b.id)).toEqual(["c", "a", "b"])
})

it("never puts a card on another, with 150 of them and half saved", () => {
  let seed = 7
  const random = (below: number) => (seed = (seed * 16807) % 2147483647) % below
  const many = Array.from({ length: 150 }, (_, i) => card(`c${i}`, 96 + 32 * random(4)))
  const arrows = Array.from({ length: 200 }, () => ({ source: `c${random(150)}`, target: `c${random(150)}` }))
  const saved = new Map(many.filter((_, i) => i % 2).map(({ id }) => [id, { x: random(3000), y: random(3000) }]))
  const began = performance.now()
  const boxes = place(many, arrows, saved)
  const took = performance.now() - began
  const wrong = boxes.flatMap((a, i) => boxes.slice(i + 1).filter((b) => !(saved.has(a.id) && saved.has(b.id)) && tooClose(a, b)))
  expect(wrong).toEqual([])
  expect(took).toBeLessThan(100)
  const own = [...arrange(many, arrows)].map(([id, p]) => ({ id, ...p, width: WIDTH, height: many.find((c) => c.id === id)!.height }))
  expect(own.flatMap((a, i) => own.slice(i + 1).filter((b) => tooClose(a, b)))).toEqual([])
})

it("goes to the nearest card in a direction", () => {
  const box = (id: string, x: number, y: number): Box => ({ id, x, y, width: WIDTH, height: 96 })
  const [middle, right, far, below, corner] = [box("m", 0, 0), box("r", 380, 20), box("f", 760, 0), box("b", 0, 140), box("c", 380, 900)]
  const all = [far, corner, below, middle, right]
  expect(nearest(middle, all, "right")?.id).toBe("r")
  expect(nearest(right, all, "left")?.id).toBe("m")
  expect(nearest(middle, all, "down")?.id).toBe("b")
  expect(nearest(below, all, "up")?.id).toBe("m")
  expect(nearest(middle, all, "up")).toBeNull()
})

it("moves the view only as far as a card needs to be seen", () => {
  const box: Box = { id: "a", x: 100, y: 100, width: WIDTH, height: 96 }
  const size = { width: 800, height: 600 }
  expect(inSight(box, { x: 0, y: 0, zoom: 1 }, size)).toBeNull()
  expect(inSight(box, { x: 500, y: 0, zoom: 1 }, size)).toEqual({ x: 420, y: 0, zoom: 1 })
  expect(inSight(box, { x: 0, y: -300, zoom: 0.5 }, size)).toEqual({ x: 0, y: -30, zoom: 0.5 })
})
