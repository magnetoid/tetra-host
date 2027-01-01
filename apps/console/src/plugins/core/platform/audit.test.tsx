import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import type { AuditPage } from "@/contract/platform"
import { openAdmin, setStage, stage } from "@/test/admin"

import { AuditList } from "./audit-list"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

const fetched = vi.fn<typeof globalThis.fetch>()
const saved = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
  fetched.mockReset().mockImplementation(async () => new Response("created_at\r\n"))
  vi.stubGlobal("fetch", fetched)
  // jsdom can't save files.
  Object.assign(URL, { createObjectURL: () => "blob:file", revokeObjectURL: () => {} })
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved(this.download, this.href) })
})

const events = () => within(screen.getByRole("table", { name: "Events" })).getAllByRole("row").slice(1)
const download = () => userEvent.click(screen.getByRole("button", { name: "Download as CSV" }))

it("lists events with their team, and filters them", async () => {
  await openAdmin("audit-log")
  expect(screen.getByText("50 events")).toBeInTheDocument()
  expect(events()[0]).toHaveTextContent("tenant.approve")
  expect(events()[0]).toHaveTextContent("No team")
  expect(events()[1]).toHaveTextContent("Northlight Studio")
  await download()
  expect(fetched).toHaveBeenLastCalledWith("/api/audit-export")
  expect(saved).toHaveBeenCalledWith("audit-log.csv", "blob:file")

  await userEvent.type(screen.getByLabelText("Person"), "ada")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=0&actor=ada")
  await waitFor(() => expect(events().every((row) => row.textContent?.includes("ada@northlight.example"))).toBe(true))
  await download()
  expect(fetched).toHaveBeenLastCalledWith("/api/audit-export?actor=ada")

  await userEvent.clear(screen.getByLabelText("Person"))
  await userEvent.type(screen.getByLabelText("Account"), "northlight")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=0&account=northlight")
  await waitFor(() => expect(screen.getByText("48 events")).toBeInTheDocument())

  await userEvent.click(screen.getByRole("button", { name: "Clear" }))
  await waitFor(() => expect(events()).toHaveLength(50))
  expect(screen.getByLabelText("Person")).toHaveValue("")
  expect(screen.queryByRole("button", { name: "Clear" })).not.toBeInTheDocument()
})

it("says why there is no file", async () => {
  fetched.mockResolvedValue(Response.json({ detail: "The backend is down." }, { status: 503 }))
  await openAdmin("audit-log")
  await download()
  expect(await screen.findByText("The backend is down.")).toBeInTheDocument()
  expect(saved).not.toHaveBeenCalled()
})

it("writes the year and the time zone", () => {
  const one = { actor_email: "a@b.example", action: "plan.update", target: "pro", details: "", created_at: "2026-12-14T03:00:00Z", team: "", through: "" }
  render(<AuditList first={{ events: [one], total: 1, limit: 50, offset: 0 }} />)
  expect(screen.getByText("14 Dec 2026, 03:00 UTC")).toBeInTheDocument()
  expect(screen.queryByText(/newest/)).not.toBeInTheDocument()
})

it("says so when the file can't hold everything", () => {
  render(<AuditList first={{ events: [], total: 10_001, limit: 50, offset: 0 }} />)
  expect(screen.getByText("The file holds the newest 10,000.")).toBeInTheDocument()
})

it("says so when nothing matches", async () => {
  await openAdmin("audit-log")
  await userEvent.type(screen.getByLabelText("Action"), "no.such")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(await screen.findByText("Clear the filter to see all of them.")).toBeInTheDocument()
  expect(screen.getByText("0 events")).toBeInTheDocument()
})

it("says so when nothing was ever recorded", async () => {
  stage.store.platform.events = []
  stage.store.team.events = []
  await openAdmin("audit-log")
  expect(screen.getByText("Nothing has been recorded yet")).toBeInTheDocument()
})

it("shows older ones on request, with the filter that is shown and not the one being typed", async () => {
  render(<AuditList first={(await server("/audit?limit=20")) as AuditPage} />)
  await userEvent.type(screen.getByLabelText("Person"), "ada")
  await userEvent.click(screen.getByRole("button", { name: "Show older" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=20")
  await waitFor(() => expect(events()).toHaveLength(50))
  expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument()
})
