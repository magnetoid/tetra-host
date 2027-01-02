import { act, cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { AppInstalled } from "@/contract/templates"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"

import { InstallProgress, type Begun } from "./install-progress"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
const onAgain = vi.fn()

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-15T12:00:00Z"), shouldAdvanceTime: true })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

/** Ghost into a project made for it. */
async function begin(name = "blog", domain: string | null = null): Promise<Begun> {
  const app = { slug: "ghost", name, domain }
  const answer = await backend<AppInstalled>("/apps/install", { method: "POST", body: { ...app, wait: false, new_project: "My Blog" } })
  return { app, answer, project: "my-blog", env: "production" }
}
const show = (begun: Begun) => render(<InstallProgress title="Ghost" begun={begun} onAgain={onAgain} />)
const seconds = (n: number) => act(() => vi.advanceTimersByTimeAsync(n * 1000))
const steps = () => within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem").map((s) => s.textContent)

it("shows each step and all that is written while it goes on, and how long it took", async () => {
  show(await begin("blog", "blog.example.com"))
  await seconds(1)
  expect(screen.getByRole("status")).toHaveTextContent("Installing Ghost…")
  expect(steps()).toEqual(["Prepareunder 1 second", "DownloadRunning", "StartWaiting", "CheckWaiting"])
  const log = screen.getByRole("region", { name: "Installation log" })
  expect(log).toHaveTextContent("→ installing Ghost as blog")
  expect(log).not.toHaveTextContent("Started")
  expect(screen.getByText("You can close this window. The installation goes on.")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Open Ghost" })).not.toBeInTheDocument()
  await seconds(9)
  expect(screen.getByRole("status")).toHaveTextContent("Ghost is installed.")
  expect(steps()).toEqual(["Prepareunder 1 second", "Download3 seconds", "Start2 seconds", "Check3 seconds"])
  expect(log).toHaveTextContent("app runs, db runs")
  expect(screen.getByText("8 seconds")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Open Ghost" })).toHaveAttribute("href", "https://blog.example.com")
  expect(screen.queryByText(/You can close this window/)).not.toBeInTheDocument()
  // Nothing more is asked once it is over.
  const asked = api.mock.calls.length
  await seconds(5)
  expect(api.mock.calls).toHaveLength(asked)
})

it("keeps the reason and the log of one that failed, and tries again in the same project", async () => {
  const begun = await begin("never-starts")
  show(begun)
  await seconds(10)
  expect(screen.getByRole("status")).toHaveTextContent("Ghost couldn't be installed.")
  expect(screen.getByText("app keeps stopping.")).toBeInTheDocument()
  expect(screen.getByRole("region", { name: "Installation log" })).toHaveTextContent("app | Error: the license key is missing")
  api.mockRejectedValueOnce(new ApiError(409, { detail: "The name 'never-starts' is taken. Choose another name." }))
  await user.click(screen.getByRole("button", { name: "Try again" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The name 'never-starts' is taken.")
  await user.click(screen.getByRole("button", { name: "Try again" }))
  expect(api).toHaveBeenLastCalledWith("/apps/install", {
    method: "POST", body: { slug: "ghost", name: "never-starts", domain: null, wait: false, environment_id: "my-blog:production" },
  })
  expect(onAgain).toHaveBeenCalledWith({ ...begun, answer: expect.objectContaining({ project: "never-starts" }) })
  expect(onAgain.mock.calls[0][0].answer.deployment_id).not.toBe(begun.answer.deployment_id)
})

it("says what the panel noted about an app that is only slow", async () => {
  const begun = await begin()
  await vi.advanceTimersByTimeAsync(10_000)
  api.mockImplementation(async (path: string) => {
    const found = await backend<{ log: string }>(path)
    return { ...found, log: `${found.log}\n! It is still starting, and goes on by itself.` }
  })
  show(begun)
  await seconds(1)
  expect(screen.getByText("It is still starting, and goes on by itself.")).toBeInTheDocument()
})

it("says when the connection is lost, and when the app was removed meanwhile", async () => {
  show(await begin())
  api.mockRejectedValue(new ApiError(503, { detail: "No answer." }))
  await seconds(1)
  expect(screen.getByText("Connection lost. Trying again.")).toBeInTheDocument()
  api.mockRejectedValue(new ApiError(404, { detail: "Deployment not found." }))
  await seconds(1)
  expect(screen.getByRole("status")).toHaveTextContent("Ghost isn't here anymore.")
  expect(screen.queryByText("Connection lost. Trying again.")).not.toBeInTheDocument()
})
