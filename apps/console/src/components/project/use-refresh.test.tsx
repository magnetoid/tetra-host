import { act, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { mayReadAgain } from "@/lib/may-read-again"
import { router } from "@/test/navigation"

import { BesideMap } from "./beside-map"
import { useEvery, useRefresh, useStaysCurrent } from "./use-refresh-while"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let hidden = false
const show = async (now: boolean) => {
  hidden = !now
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")))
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
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

it("looks again only while the window can be seen, and at once when it comes back", async () => {
  renderHook(() => useRefresh(3000))
  await pass(3000)
  await pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(2)
  await show(false)
  await pass(60_000)
  expect(router.refresh).toHaveBeenCalledTimes(2)
  await show(true)
  expect(router.refresh).toHaveBeenCalledTimes(3)
  await pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(4)
})

it("does nothing without a time", async () => {
  renderHook(() => useRefresh(null))
  await pass(60_000)
  await show(false)
  await show(true)
  expect(router.refresh).not.toHaveBeenCalled()
})

it("reads the page every half minute, and every three seconds while something is on its way", async () => {
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { initialProps: { busy: false } })
  await pass(29_000)
  expect(router.refresh).not.toHaveBeenCalled()
  await pass(1000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
  rerender({ busy: true })
  await pass(3000)
  await pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(3)
})

it("leaves the slow reading to the map when it is beside it", async () => {
  const wrapper = ({ children }: { children: ReactNode }) => <BesideMap value={true}>{children}</BesideMap>
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { wrapper, initialProps: { busy: false } })
  await pass(60_000)
  expect(router.refresh).not.toHaveBeenCalled()
  rerender({ busy: true })
  await pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
})

it("leaves the page as it is while the panel doesn't answer", async () => {
  vi.mocked(mayReadAgain).mockResolvedValue(false)
  renderHook(() => useRefresh(3000))
  await pass(9000)
  expect(mayReadAgain).toHaveBeenCalledTimes(3)
  expect(router.refresh).not.toHaveBeenCalled()
  vi.mocked(mayReadAgain).mockResolvedValue(true)
  await pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
})

it("starts the next reading only when the last one is done", async () => {
  let done = () => {}
  const read = vi.fn(() => new Promise<void>((resolve) => (done = resolve)))
  renderHook(() => useEvery(3000, read))
  await pass(3000)
  expect(read).toHaveBeenCalledTimes(1)
  await pass(30_000)
  await show(false)
  await show(true)
  expect(read).toHaveBeenCalledTimes(1)
  await act(async () => done())
  await pass(3000)
  expect(read).toHaveBeenCalledTimes(2)
})

it("doesn't read a page that was left while it asked", async () => {
  let answer: (may: boolean) => void
  vi.mocked(mayReadAgain).mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)))
  const { unmount } = renderHook(() => useRefresh(3000))
  await pass(3000)
  unmount()
  await act(async () => answer(true))
  expect(router.refresh).not.toHaveBeenCalled()
})
