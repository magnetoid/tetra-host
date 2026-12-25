import { act, renderHook, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { CardPlace } from "@/contract/map"
import { ApiError } from "@/lib/errors"

import { usePlaces } from "./use-places"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const toast = vi.hoisted(() => Object.assign(vi.fn(), { error: vi.fn() }))
vi.mock("sonner", () => ({ toast }))

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  api.mockResolvedValue(undefined)
})
afterEach(() => void vi.useRealTimers())

const PATH = "/console/projects/shop/map/places?env=staging"
const at = (card: string, x: number, y = 0): CardPlace => ({ card, x, y })
const start = (given: CardPlace[] | null) =>
  renderHook(({ places }: { places: CardPlace[] | null }) => usePlaces(PATH, places), { initialProps: { places: given } })
const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))
type Hook = ReturnType<typeof start>["result"]
const shown = (hook: Hook) => Object.fromEntries([...hook.current.saved].map(([card, { x }]) => [card, x]))

it("saves what moved half a second later, in one go", async () => {
  const { result } = start([at("a", 1), at("b", 2)])
  act(() => result.current.save([at("a", 20)], []))
  await wait(300)
  act(() => result.current.save([at("a", 40)], [at("c", 5)]))
  expect(shown(result)).toEqual({ a: 40, b: 2, c: 5 })
  await wait(499)
  expect(api).not.toHaveBeenCalled()
  await wait(1)
  expect(api.mock.calls).toEqual([[PATH, { method: "PUT", keepalive: true, body: { places: [at("a", 40)], others: [at("c", 5)] } }]])
})

it("keeps a card where it was put through an answer that is older", async () => {
  const { result, rerender } = start([at("a", 1)])
  act(() => result.current.save([at("a", 20)], []))
  rerender({ places: [at("a", 1)] })
  expect(shown(result)).toEqual({ a: 20 })
  await wait(500)
  rerender({ places: [at("a", 1)] })
  expect(shown(result)).toEqual({ a: 20 })
  // Somebody else has moved it since.
  rerender({ places: [at("a", 60)] })
  expect(shown(result)).toEqual({ a: 60 })
})

it("puts a card back when its place can't be kept, and says why", async () => {
  api.mockRejectedValue(new ApiError(403, { detail: "Only owners and admins can do this." }))
  const { result } = start([at("a", 1)])
  act(() => result.current.save([at("a", 20)], []))
  await wait(500)
  expect(shown(result)).toEqual({ a: 1 })
  expect(toast.error).toHaveBeenCalledWith("Only owners and admins can do this.")
})

it("puts a card back where it was last kept, not where it was before that", async () => {
  const { result } = start([at("a", 1)])
  act(() => result.current.save([at("a", 20)], []))
  await wait(500)
  api.mockRejectedValue(new Error("offline"))
  act(() => result.current.save([at("a", 40)], []))
  await wait(500)
  expect(shown(result)).toEqual({ a: 20 })
})

it("keeps what it knows when the places can't be read", async () => {
  const { result, rerender } = start(null)
  expect(result.current.known).toBe(false)
  rerender({ places: [at("a", 1)] })
  expect(result.current.known).toBe(true)
  rerender({ places: null })
  expect(shown(result)).toEqual({ a: 1 })
  expect(result.current.known).toBe(true)
})

it("leaves a card that was moved while the map was being tidied up", async () => {
  let answer = () => {}
  api.mockImplementationOnce(() => new Promise<void>((done) => { answer = done }))
  const { result } = start([at("a", 1), at("b", 2)])
  act(() => void result.current.tidy())
  await wait(0)
  act(() => result.current.save([at("a", 40)], []))
  answer()
  await wait(0)
  expect(shown(result)).toEqual({ a: 40 })
})

it("saves at once when the map is left", async () => {
  const { result, unmount } = start([])
  act(() => result.current.save([at("a", 20)], []))
  unmount()
  await wait(0)
  expect(api).toHaveBeenCalledOnce()
})

it("forgets all places, and brings them back", async () => {
  const { result, rerender } = start([at("a", 1), at("b", 2)])
  act(() => void result.current.tidy())
  await wait(0)
  expect(api).toHaveBeenCalledWith(PATH, { method: "DELETE" })
  expect(shown(result)).toEqual({})
  // Asked before the places were forgotten.
  rerender({ places: [at("a", 1), at("b", 2)] })
  expect(shown(result)).toEqual({})
  const [, { action }] = toast.mock.calls[0]
  expect(action.label).toBe("Undo")
  act(() => action.onClick())
  expect(shown(result)).toEqual({ a: 1, b: 2 })
  await wait(500)
  expect(api).toHaveBeenLastCalledWith(PATH, { method: "PUT", keepalive: true, body: { places: [at("a", 1), at("b", 2)], others: [] } })
})

it("keeps the places when they can't be forgotten", async () => {
  api.mockRejectedValue(new Error("offline"))
  const { result } = start([at("a", 1)])
  act(() => void result.current.tidy())
  await wait(0)
  vi.useRealTimers()
  await waitFor(() => expect(toast.error).toHaveBeenCalled())
  expect(shown(result)).toEqual({ a: 1 })
})
