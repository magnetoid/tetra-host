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

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

const events = () => within(screen.getByRole("list", { name: "Events" })).getAllByRole("listitem")
const download = () => screen.getByRole("link", { name: "Download as CSV" })

it("lists events with their team, and filters them", async () => {
  await openAdmin("audit-log")
  expect(screen.getByText("50 events")).toBeInTheDocument()
  expect(events()[0]).toHaveTextContent("tenant.approve")
  expect(events()[0]).toHaveTextContent("No team")
  expect(events()[1]).toHaveTextContent("Northlight Studio")
  expect(download()).toHaveAttribute("href", "/api/audit-export")

  await userEvent.type(screen.getByLabelText("Person"), "ada")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=0&actor=ada")
  await waitFor(() => expect(events().every((li) => li.textContent?.includes("ada@northlight.example"))).toBe(true))
  expect(download()).toHaveAttribute("href", "/api/audit-export?actor=ada")

  await userEvent.click(screen.getByRole("button", { name: "Clear" }))
  await waitFor(() => expect(events()).toHaveLength(50))
  expect(screen.getByLabelText("Person")).toHaveValue("")
  expect(screen.queryByRole("button", { name: "Clear" })).not.toBeInTheDocument()
})

it("says so when nothing matches", async () => {
  await openAdmin("audit-log")
  await userEvent.type(screen.getByLabelText("Action"), "no.such")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(await screen.findByText("No events match. Clear the filter to see all of them.")).toBeInTheDocument()
  expect(screen.getByText("0 events")).toBeInTheDocument()
})

it("says so when nothing was ever recorded", async () => {
  stage.store.platform.events = []
  stage.store.team.events = []
  await openAdmin("audit-log")
  expect(screen.getByText("Nothing has been recorded yet.")).toBeInTheDocument()
})

it("shows older ones on request, with the filter that is shown and not the one being typed", async () => {
  render(<AuditList first={(await server("/audit?limit=20")) as AuditPage} />)
  await userEvent.type(screen.getByLabelText("Person"), "ada")
  await userEvent.click(screen.getByRole("button", { name: "Show older" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=20")
  await waitFor(() => expect(events()).toHaveLength(50))
  expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument()
})
