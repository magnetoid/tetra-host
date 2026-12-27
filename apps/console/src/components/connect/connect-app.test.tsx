import { act, fireEvent, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { AiAppRequest } from "@/contract/ai-app-request"
import { ApiError } from "@/lib/errors"

import { ConnectApp } from "./connect-app"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const left = vi.hoisted(() => ({ leaveFor: vi.fn(), leaveForApp: vi.fn() }))
vi.mock("@/lib/leave-for", () => left)

const ASKED: AiAppRequest = {
  app: "Claude", host: "claude.ai", goesTo: null, local: false,
  person: { id: "p1", email: "olive@acme.example", team: "Acme" },
  name: "Claude 2", may: ["look", "change"], cancel: "https://claude.ai/back?error=access_denied", problem: null,
}
const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
const QUERY = "client_id=https%3A%2F%2Fclaude.ai%2Fapp&state=a%2Bb"
const wait = (ms: number) => act(async () => vi.advanceTimersByTimeAsync(ms))
/** The screen as somebody meets it who has had a moment to look. */
async function show(changes: Partial<AiAppRequest> = {}) {
  const shown = render(<ConnectApp asked={{ ...ASKED, ...changes }} query={QUERY} />)
  await wait(1000)
  return shown
}
const press = (name: string) => user.click(screen.getByRole("button", { name }))
const wentNowhere = () => {
  expect(left.leaveFor).not.toHaveBeenCalled()
  expect(left.leaveForApp).not.toHaveBeenCalled()
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.spyOn(document, "hasFocus").mockReturnValue(true)
  api.mockResolvedValue({ address: "https://claude.ai/back?code=c" })
})
afterEach(() => vi.useRealTimers())

it("says whose app it is and who is asked", async () => {
  await show()
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Connect Claude to Tetra?")
  expect(screen.getByText("Website").nextElementSibling).toHaveTextContent(/^claude\.ai$/)
  expect(screen.getByText("olive@acme.example", { exact: false })).toHaveTextContent("olive@acme.example, team Acme")
  expect(screen.getByLabelText("Name")).toHaveValue("Claude 2")
  expect(screen.getByRole("radio", { name: /^Only look/ })).toBeChecked()
  expect(screen.getByRole("radio", { name: /^Look and make changes/ })).not.toBeChecked()
  expect(screen.getByText("What it reads, such as names, addresses and logs, goes to the company that runs it.")).toBeInTheDocument()
  expect(screen.getByText("It ends when you disconnect it, when it isn't used for 90 days, or after a year.")).toBeInTheDocument()
  expect(screen.queryByText(/Goes to/)).not.toBeInTheDocument()
  wentNowhere()
})

it("names another place that the answer goes to", async () => {
  const { unmount } = await show({ goesTo: "example.net" })
  expect(screen.getByText("Goes to example.net")).toBeInTheDocument()
  expect(screen.queryByText(/program on this computer/)).not.toBeInTheDocument()
  unmount()
  await show({ goesTo: "localhost", local: true })
  expect(screen.getByText("Goes to localhost")).toBeInTheDocument()
  expect(screen.getByText("This goes to a program on this computer. Go on only if you just started it there.")).toBeInTheDocument()
})

it("has no second choice where the team allows none, and leaves out one it doesn't know", async () => {
  const { unmount } = await show({ may: ["look"] })
  expect(screen.getAllByRole("radio")).toHaveLength(1)
  expect(screen.getByText("Your team lets AI apps only look.")).toBeInTheDocument()
  unmount()
  await show({ may: ["look", "ask", "change"] as AiAppRequest["may"] })
  expect(screen.getAllByRole("radio")).toHaveLength(2)
  expect(screen.queryByText("Your team lets AI apps only look.")).not.toBeInTheDocument()
})

it("connects with what was shown and chosen", async () => {
  await show()
  await user.clear(screen.getByLabelText("Name"))
  expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled()
  await user.type(screen.getByLabelText("Name"), "Claude at work")
  await user.click(screen.getByRole("radio", { name: /^Look and make changes/ }))
  await press("Connect")
  expect(api).toHaveBeenCalledWith("/console/ai-apps/approve", {
    method: "POST", body: { query: QUERY, personId: "p1", name: "Claude at work", may: "change" },
  })
  expect(left.leaveForApp).toHaveBeenCalledExactlyOnceWith("https://claude.ai/back?code=c")
  expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled()
})

it("stays when it is refused, and can be tried again", async () => {
  const text = "You are signed in as somebody else now. Reload the page."
  api.mockRejectedValueOnce(new ApiError(409, { detail: text }))
  await show()
  await press("Connect")
  expect(await screen.findByRole("alert")).toHaveTextContent(text)
  wentNowhere()
  await press("Connect")
  expect(left.leaveForApp).toHaveBeenCalledOnce()
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
})

it("stays when the answer leads somewhere a browser shouldn't go", async () => {
  left.leaveForApp.mockImplementationOnce(() => { throw new Error("no") })
  await show()
  await press("Connect")
  expect(await screen.findByRole("alert")).toHaveTextContent("The app's address can't be opened. Nothing was sent to it.")
})

it("goes back without connecting", async () => {
  await show()
  await press("Cancel")
  expect(left.leaveForApp).toHaveBeenCalledExactlyOnceWith(ASKED.cancel)
  expect(api).not.toHaveBeenCalled()
})

it("says what is wrong and offers only the way back", async () => {
  await show({ problem: "The app asks for a way of connecting that Tetra doesn't have." })
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Claude can't connect")
  expect(screen.getByText("Website").nextElementSibling).toHaveTextContent(/^claude\.ai$/)
  expect(screen.getByText("The app asks for a way of connecting that Tetra doesn't have.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument()
  wentNowhere()
  await press("Go back")
  expect(left.leaveForApp).toHaveBeenCalledExactlyOnceWith(ASKED.cancel)
})

it("lets somebody else sign in, and comes back here", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response(null, { status: 204 }))
  vi.stubGlobal("fetch", fetch)
  await show()
  await press("Use another account")
  expect(fetch).toHaveBeenCalledWith("/api/session", { method: "DELETE" })
  await vi.waitFor(() => expect(left.leaveFor).toHaveBeenCalledWith(`/auth/login?next=${encodeURIComponent(`/connect?${QUERY}`)}`))
  fetch.mockRejectedValueOnce(new TypeError())
  left.leaveFor.mockClear()
  await press("Use another account")
  expect(await screen.findByRole("alert")).toHaveTextContent("You're still signed in.")
  expect(left.leaveFor).not.toHaveBeenCalled()
})

it("can't be connected by a click that was meant for a window before it", async () => {
  const button = () => screen.getByRole("button", { name: "Connect" })
  render(<ConnectApp asked={ASKED} query={QUERY} />)
  expect(button()).toBeDisabled()
  fireEvent.submit(button().closest("form")!)
  expect(api).not.toHaveBeenCalled()
  await wait(1000)
  expect(button()).toBeEnabled()

  // Another window comes on top, and goes away between the two halves of a double click.
  vi.mocked(document.hasFocus).mockReturnValue(false)
  fireEvent.blur(window)
  await wait(5000)
  expect(button()).toBeDisabled()
  vi.mocked(document.hasFocus).mockReturnValue(true)
  fireEvent.focus(window)
  fireEvent.submit(button().closest("form")!)
  await wait(500)
  expect(button()).toBeDisabled()
  expect(api).not.toHaveBeenCalled()
  await wait(500)
  await press("Connect")
  expect(api).toHaveBeenCalledOnce()
})
