import { afterEach, expect, it, vi } from "vitest"

import { countTo, motionOff, play } from "./motion"

const asks = (reduce: boolean) =>
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: reduce && query.includes("reduce") }))

afterEach(() => { delete (Element.prototype as { animate?: unknown }).animate })

it("plays nothing where the browser can't animate", () => {
  asks(false)
  expect(motionOff()).toBe(true)
  expect(play(document.createElement("div"), [{ opacity: 0 }, { opacity: 1 }], 200)).toBeUndefined()
})

it("plays nothing for people who asked for less motion", () => {
  const animate = vi.fn()
  Element.prototype.animate = animate
  asks(true)
  expect(motionOff()).toBe(true)
  expect(play(document.createElement("div"), [{ opacity: 0 }, { opacity: 1 }], 200)).toBeUndefined()
  expect(animate).not.toHaveBeenCalled()
})

it("plays otherwise, and not on a missing element", () => {
  const animate = vi.fn(() => "playing")
  Element.prototype.animate = animate as unknown as Element["animate"]
  asks(false)
  expect(motionOff()).toBe(false)
  expect(play(document.createElement("div"), [{ opacity: 0 }, { opacity: 1 }], 200)).toBe("playing")
  expect(animate).toHaveBeenCalledWith([{ opacity: 0 }, { opacity: 1 }], expect.objectContaining({ duration: 200 }))
  expect(play(null, [], 200)).toBeUndefined()
})

it("counts up to a number, keeping how it is written", () => {
  expect(countTo("$1,234.50", 0.5)).toBe("$617.25")
  expect(countTo("$1,234.50", 1)).toBe("$1,234.50")
  expect(countTo("1,200 calls", 0)).toBe("0 calls")
  expect(countTo("12", 0.5)).toBe("6")
  expect(countTo("3 of 5", 0.5)).toBe("2 of 5")
  // Nothing to count.
  expect(countTo("None", 0.3)).toBe("None")
  expect(countTo("", 0.3)).toBe("")
})
