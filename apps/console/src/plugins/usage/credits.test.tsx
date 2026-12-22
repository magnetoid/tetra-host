import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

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

const row = (name: string) => within(screen.getByRole("list", { name: "Teams' credit" })).getByText(name).closest("li")!

it("shows what each team has and what it spent", async () => {
  await openAdmin("ai-credits")
  expect(row("Northlight Studio")).toHaveTextContent("Balance $42.50")
  expect(row("Northlight Studio")).toHaveTextContent("Spent in 30 days $17.25")
  expect(row("Northlight Studio")).toHaveTextContent("1,280 calls")
  expect(row("Harbor Cafe")).toHaveTextContent("Balance $0.00")
  expect(row("Old Mill")).toHaveTextContent("Balance $3.10")
})

it("adds credit after asking, and says the new balance", async () => {
  await openAdmin("ai-credits")
  const field = screen.getByLabelText("Credit to add to Old Mill, in dollars")
  await userEvent.type(field, "25")
  await userEvent.click(screen.getByRole("button", { name: "Add credit to Old Mill" }))
  expect(client).not.toHaveBeenCalled()
  const asked = within(screen.getByRole("alertdialog", { name: "Add $25.00 to Old Mill?" }))
  expect(asked.getByText("The team can spend it at once. It can't be taken back here.")).toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Add credit" }))
  expect(client).toHaveBeenCalledWith("/billing/credits", { method: "POST", body: { tenant_id: "t-old-mill", amount_usd: 25 } })
  expect(await screen.findByText("Old Mill now has $28.10")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
  await waitFor(() => expect(field).toHaveValue(""))
})

it.each(["12.345", "0", "-5", "abc"])("sends nothing for %s", async (typed) => {
  await openAdmin("ai-credits")
  await userEvent.type(screen.getByLabelText("Credit to add to Harbor Cafe, in dollars"), typed)
  await userEvent.click(screen.getByRole("button", { name: "Add credit to Harbor Cafe" }))
  expect(within(row("Harbor Cafe")).getByRole("alert")).toHaveTextContent("Type an amount above 0, in dollars and cents.")
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
  expect(client).not.toHaveBeenCalled()
})

it("says so when there are no teams", async () => {
  stage.store.platform.teams = []
  await openAdmin("ai-credits")
  expect(screen.getByText("No team has AI credit yet. Teams appear here once they exist.")).toBeInTheDocument()
})
