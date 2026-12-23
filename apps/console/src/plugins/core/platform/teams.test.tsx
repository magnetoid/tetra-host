import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/errors"
import { openAdmin, setStage, stage } from "@/test/admin"
import { router } from "@/test/navigation"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

it("lists teams with the waiting ones first", async () => {
  await openAdmin("teams")
  const rows = within(screen.getByRole("table", { name: "Teams" })).getAllByRole("row").slice(1)
  expect(rows.map((row) => row.querySelector("p")?.textContent)).toEqual([
    "Field Notes", "Paper Kite", "Northlight Studio", "Harbor Cafe", "Old Mill", "Tin Drum",
  ])
  expect(within(rows[0]).getByText("Waiting")).toBeInTheDocument()
  expect(within(rows[1]).getByText("No plan")).toBeInTheDocument()
})

it("lists them all, however many there are", async () => {
  const [one] = stage.store.platform.teams
  stage.store.platform.teams = Array.from({ length: 501 }, (_, i) => ({ ...one, id: `t-${i}`, slug: `team-${i}`, name: `Team ${i}` }))
  await openAdmin("teams")
  expect(screen.getByText("Team 500")).toBeInTheDocument()
}, 20_000)

it("offers only the steps the backend allows", async () => {
  await openAdmin("teams")
  const buttons = within(screen.getByRole("table", { name: "Teams" })).getAllByRole("button")
  expect(buttons.map((b) => b.getAttribute("aria-label"))).toEqual([
    "Approve Field Notes", "Reject Field Notes", "Approve Paper Kite", "Reject Paper Kite",
    "Suspend Northlight Studio", "Suspend Harbor Cafe", "Reactivate Old Mill",
  ])
})

it("approves at once, and asks before suspending", async () => {
  await openAdmin("teams")
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(client).toHaveBeenCalledWith("/tenants/field-notes/approve", { method: "POST" })
  expect(await screen.findByText("Field Notes approved")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()

  await userEvent.click(screen.getByRole("button", { name: "Suspend Harbor Cafe" }))
  expect(client).not.toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", expect.anything())
  const asked = within(screen.getByRole("alertdialog", { name: "Suspend Harbor Cafe?" }))
  await userEvent.click(asked.getByRole("button", { name: "Suspend" }))
  expect(client).toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", { method: "POST" })
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument())
})

it("says so when somebody else was faster", async () => {
  await openAdmin("teams")
  client.mockRejectedValueOnce(new ApiError(409, { detail: "Cannot approve a tenant in status 'active'." }))
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(await screen.findByText("Field Notes was changed by somebody else. The list is up to date now.")).toBeInTheDocument()
  expect(screen.queryByText(/tenant/)).not.toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})

it("says how teams get here when there are none", async () => {
  stage.store.platform.teams = []
  await openAdmin("teams")
  expect(screen.getByText("No teams yet")).toBeInTheDocument()
  expect(screen.getByText("A team appears here when somebody signs up.")).toBeInTheDocument()
})

it("is for platform admins only", async () => {
  stage.role = "owner"
  await openAdmin("teams")
  expect(screen.getByText("Only platform admins can open this page.")).toBeInTheDocument()
  expect(server.mock.calls.filter(([path]) => path.startsWith("/tenants"))).toEqual([])
})
