import { act, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { router } from "@/test/navigation"

import { BesideMap } from "./beside-map"
import { useRefresh, useStaysCurrent } from "./use-refresh-while"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let hidden = false
const show = (now: boolean) => {
  hidden = !now
  act(() => void document.dispatchEvent(new Event("visibilitychange")))
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  hidden = false
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})
const pass = (ms: number) => act(() => void vi.advanceTimersByTime(ms))

it("looks again only while the window can be seen, and at once when it comes back", () => {
  renderHook(() => useRefresh(3000))
  pass(6000)
  expect(router.refresh).toHaveBeenCalledTimes(2)
  show(false)
  pass(60_000)
  expect(router.refresh).toHaveBeenCalledTimes(2)
  show(true)
  expect(router.refresh).toHaveBeenCalledTimes(3)
  pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(4)
})

it("does nothing without a time", () => {
  renderHook(() => useRefresh(null))
  pass(60_000)
  show(false)
  show(true)
  expect(router.refresh).not.toHaveBeenCalled()
})

it("reads the page every half minute, and every three seconds while something is on its way", () => {
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { initialProps: { busy: false } })
  pass(29_000)
  expect(router.refresh).not.toHaveBeenCalled()
  pass(1000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
  rerender({ busy: true })
  pass(6000)
  expect(router.refresh).toHaveBeenCalledTimes(3)
})

it("leaves the slow reading to the map when it is beside it", () => {
  const wrapper = ({ children }: { children: ReactNode }) => <BesideMap value={true}>{children}</BesideMap>
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { wrapper, initialProps: { busy: false } })
  pass(60_000)
  expect(router.refresh).not.toHaveBeenCalled()
  rerender({ busy: true })
  pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
})
