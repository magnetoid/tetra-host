import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { LogLine } from "@/contract/projects"
import { ApiError } from "@/lib/errors"

import { LogsView } from "./logs-view"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTimeAsync(ms) })
const wait = (seconds: number) => act(() => vi.advanceTimersByTimeAsync(seconds * 1000))
const output = () => screen.getByRole("region", { name: "Output", hidden: true })
const texts = () => [...output().querySelectorAll("[data-line] > span:last-child")].map((el) => el.textContent)

const at = (second: number, text: string, more: Partial<LogLine> = {}): LogLine =>
  ({ time: `2026-12-23T10:00:0${second}Z`, container: "", level: "info", text, follows: false, ...more })
const LINES = [
  at(1, "GET / 200"), at(2, "Error: no table", { level: "error" }), at(2, "    at db.js:3", { level: "error", follows: true }),
  at(3, "disk is nearly full", { level: "warning" }), at(4, 'saved {"id":7}'),
]

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal("jest", { advanceTimersByTime: (ms: number) => vi.advanceTimersByTime(ms) })
  api.mockReset().mockResolvedValue({ lines: LINES, more: false })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function open(props: object = {}) {
  render(<LogsView path="/logs?env=production" {...props} />)
  await wait(0)
}

it("reads the output again and again, until it is paused", async () => {
  render(<LogsView path="/logs?env=production" />)
  expect(output()).toHaveTextContent("Loading")
  await wait(0)
  expect(texts()).toEqual(LINES.map((l) => l.text))
  expect(output()).toHaveTextContent("23 December, times in UTC10:00:01GET / 200")
  expect(screen.getByText(/^5 lines, 1 error and 1 warning\./)).toBeInTheDocument()
  api.mockResolvedValue({ lines: [at(5, "new")], more: false })
  await wait(3)
  expect(texts()).toEqual(["new"])
  await user.click(screen.getByRole("button", { name: "Pause" }))
  const before = api.mock.calls.length
  await wait(10)
  expect(api).toHaveBeenCalledTimes(before)
  // A pause stops new lines, but another period is another question.
  await user.selectOptions(screen.getByRole("combobox", { name: "From when" }), "Last hour")
  await wait(10)
  expect(api).toHaveBeenCalledTimes(before + 1)
  expect(api).toHaveBeenLastCalledWith("/logs?env=production&lines=500&period=1h")
  await user.click(screen.getByRole("button", { name: "Continue" }))
  await wait(3)
  expect(api.mock.calls.length).toBeGreaterThan(before + 1)
})

it("finds lines, marks them and picks out errors", async () => {
  await open()
  await user.type(screen.getByRole("searchbox", { name: "Search the log" }), "TABLE")
  expect(texts()).toEqual(["Error: no table"])
  expect(output().querySelector("mark")).toHaveTextContent("table")
  expect(screen.getByText(/^1 of 5 lines, 1 error\./)).toBeInTheDocument()
  await user.clear(screen.getByRole("searchbox"))
  const which = screen.getByRole("combobox", { name: "Which lines" })
  await user.selectOptions(which, "Only errors")
  expect(texts()).toEqual(["Error: no table", "    at db.js:3"])
  await user.selectOptions(which, "Errors and warnings")
  expect(texts()).toHaveLength(3)
  await user.type(screen.getByRole("searchbox"), "GET")
  expect(output()).toHaveTextContent("No line matches.")
})

it("can begin with the errors only", async () => {
  await open({ level: "error" })
  expect(texts()).toEqual(["Error: no table", "    at db.js:3"])
})

it("picks one container when there are more", async () => {
  await open()
  expect(screen.queryByRole("combobox", { name: "Container" })).not.toBeInTheDocument()
  api.mockResolvedValue({ lines: [at(1, "a", { container: "web-1" }), at(2, "b", { container: "worker-1" })], more: false })
  await wait(3)
  await user.selectOptions(screen.getByRole("combobox", { name: "Container" }), "worker-1")
  expect(texts()).toEqual(["b"])
})

it("goes further back, up to the most there is", async () => {
  api.mockResolvedValue({ lines: LINES, more: true })
  await open()
  for (const amount of [1500, 5000]) {
    await user.click(screen.getByRole("button", { name: "Load older lines" }))
    await wait(0)
    expect(api).toHaveBeenLastCalledWith(`/logs?env=production&lines=${amount}`)
  }
  expect(screen.queryByRole("button", { name: "Load older lines" })).not.toBeInTheDocument()
  expect(output()).toHaveTextContent("There are older lines, but no more than these can be shown.")
})

it("opens one line in full, and goes back to it", async () => {
  await open()
  await user.click(screen.getByText('saved {"id":7}'))
  const dialog = within(screen.getByRole("dialog", { name: "Log line" }))
  expect(dialog.getByRole("region", { name: "The whole line" }).textContent).toBe('saved\n{\n  "id": 7\n}')
  expect(dialog.getByRole("region", { name: "Just before and after" })).toHaveTextContent("GET / 200")
  expect(dialog.getByText(/^23 December 2026 at 10:00:04.000 UTC|^23 December 2026,? 10:00:04.000 UTC/)).toBeInTheDocument()
  // New lines don't change what is being read.
  api.mockResolvedValue({ lines: [at(5, "new")], more: false })
  await wait(3)
  expect(dialog.getByRole("region", { name: "The whole line" })).toHaveTextContent("saved")
  await user.click(dialog.getByRole("button", { name: "Close" }))
  await wait(1)
  // That line is gone by now, so the log itself has the focus.
  expect(output()).toHaveFocus()
})

it("moves from line to line with the arrows", async () => {
  await open()
  act(() => output().focus())
  await user.keyboard("{ArrowUp}{ArrowUp}")
  expect(document.activeElement).toHaveAccessibleName("Warning 10:00:03, open: disk is nearly full")
  await user.keyboard("{Enter}")
  expect(screen.getByRole("dialog")).toBeInTheDocument()
  await user.keyboard("{Escape}")
  await wait(1)
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  expect(document.activeElement).toHaveAccessibleName("Warning 10:00:03, open: disk is nearly full")
})

it("fills the screen until Escape, and keeps what is behind it out of reach", async () => {
  render(<button>Elsewhere</button>)
  await open()
  const behind = screen.getByText("Elsewhere").parentElement!
  await user.click(screen.getByRole("button", { name: "Full screen" }))
  expect(behind).toHaveAttribute("inert")
  // Escape closes an open line first.
  await user.click(screen.getByText("GET / 200"))
  await user.keyboard("{Escape}")
  await wait(1)
  expect(behind).toHaveAttribute("inert")
  await user.keyboard("{Escape}")
  expect(behind).not.toHaveAttribute("inert")
  expect(screen.getByRole("button", { name: "Full screen" })).toHaveAttribute("aria-pressed", "false")
})

it("downloads the lines that are shown", async () => {
  const made = vi.fn<(blob: Blob) => string>(() => "blob:x")
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() }))
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
  await open({ level: "error", name: "web-logs" })
  fireEvent.click(screen.getByRole("button", { name: "Download these lines" }))
  expect((click.mock.contexts[0] as HTMLAnchorElement).download).toBe("web-logs.txt")
  expect(made.mock.calls[0][0].size).toBe("2026-12-23T10:00:02Z Error: no table\n2026-12-23T10:00:02Z     at db.js:3\n".length)
})

it("keeps the last lines while the server doesn't answer, and says so", async () => {
  await open()
  api.mockRejectedValue(new ApiError(503, { detail: "Docker didn't answer." }))
  await wait(3)
  expect(screen.getByRole("alert")).toHaveTextContent("Docker didn't answer.")
  expect(texts()).toContain("GET / 200")
  api.mockResolvedValue({ lines: [], more: false })
  await wait(3)
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  expect(output()).toHaveTextContent("The app hasn't written anything yet.")
})
