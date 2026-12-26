import { act, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { LoadError } from "./load-error"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let hidden = false
beforeEach(() => {
  hidden = false
  vi.useFakeTimers()
  vi.spyOn(console, "error").mockImplementation(() => {})
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})
const pass = (ms: number) => act(() => void vi.advanceTimersByTime(ms))

it("tries again by itself, but not while nobody looks", () => {
  const retry = vi.fn()
  render(<LoadError error={new Error("down")} unstable_retry={retry} />)
  expect(screen.getByText(/It tries again by itself\.$/)).toBeInTheDocument()
  pass(10_000)
  expect(retry).toHaveBeenCalledTimes(1)
  hidden = true
  act(() => void document.dispatchEvent(new Event("visibilitychange")))
  pass(60_000)
  expect(retry).toHaveBeenCalledTimes(1)
})
