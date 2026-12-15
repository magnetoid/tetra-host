import { act, cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/errors"

import { LogsView } from "./logs-view"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTimeAsync(ms) })
const wait = (seconds: number) => act(() => vi.advanceTimersByTimeAsync(seconds * 1000))
const output = () => screen.getByRole("region", { name: "Output" }).textContent

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal("jest", { advanceTimersByTime: (ms: number) => vi.advanceTimersByTime(ms) })
  api.mockReset().mockResolvedValue({ lines: ["GET / 200", "Error: no table", "GET /menu 200"] })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it("reads the output again and again, until it is paused", async () => {
  render(<LogsView path="/logs" />)
  expect(output()).toBe("Loading")
  await wait(0)
  expect(output()).toBe("GET / 200Error: no tableGET /menu 200")
  api.mockResolvedValue({ lines: ["new"] })
  await wait(3)
  expect(output()).toBe("new")
  await user.click(screen.getByRole("button", { name: "Pause" }))
  const before = api.mock.calls.length
  await wait(10)
  expect(api).toHaveBeenCalledTimes(before)
  await user.click(screen.getByRole("button", { name: "Continue" }))
  expect(api.mock.calls.length).toBeGreaterThan(before)
})

it("finds lines and picks out errors", async () => {
  render(<LogsView path="/logs" />)
  await wait(0)
  await user.type(screen.getByRole("searchbox", { name: "Search the logs" }), "MENU")
  expect(output()).toBe("GET /menu 200")
  await user.click(screen.getByRole("button", { name: "Only errors" }))
  expect(output()).toBe("No line matches.")
  await user.clear(screen.getByRole("searchbox"))
  expect(output()).toBe("Error: no table")
})

it("keeps the last lines while the server doesn't answer, and says so", async () => {
  render(<LogsView path="/logs" />)
  await wait(0)
  api.mockRejectedValue(new ApiError(503, { detail: "Docker didn't answer." }))
  await wait(3)
  expect(screen.getByRole("alert")).toHaveTextContent("Docker didn't answer.")
  expect(output()).toContain("GET /menu 200")
  api.mockResolvedValue({ lines: [] })
  await wait(3)
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  expect(output()).toBe("The app hasn't written anything yet.")
})
