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
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

it("tries again by itself, but not while nobody looks", async () => {
  const retry = vi.fn()
  render(<LoadError error={new Error("down")} unstable_retry={retry} />)
  expect(screen.getByText(/It tries again by itself\.$/)).toBeInTheDocument()
  await pass(10_000)
  expect(retry).toHaveBeenCalledTimes(1)
  hidden = true
  act(() => void document.dispatchEvent(new Event("visibilitychange")))
  await pass(60_000)
  expect(retry).toHaveBeenCalledTimes(1)
})
