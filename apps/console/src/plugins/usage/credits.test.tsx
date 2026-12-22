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
  const field = screen.getByLabelText("Credit to add to Old Mill (old-mill), in dollars")
  await userEvent.type(field, "25")
  await userEvent.click(screen.getByRole("button", { name: "Add credit to Old Mill (old-mill)" }))
  expect(client).not.toHaveBeenCalled()
  const asked = within(screen.getByRole("alertdialog", { name: "Add $25.00 to Old Mill (old-mill)?" }))
  expect(asked.getByText("The team can spend it at once. It can't be taken back here.")).toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Add credit" }))
  expect(client).toHaveBeenCalledWith("/billing/credits", { method: "POST", body: { tenant_id: "t-old-mill", amount_usd: 25 } })
  expect(await screen.findByText("Old Mill (old-mill) now has $28.10")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
  await waitFor(() => expect(field).toHaveValue(""))
})

it.each(["12.345", "0", "-5", "abc"])("sends nothing for %s", async (typed) => {
  await openAdmin("ai-credits")
  await userEvent.type(screen.getByLabelText("Credit to add to Harbor Cafe (harbor-cafe), in dollars"), typed)
  await userEvent.click(screen.getByRole("button", { name: "Add credit to Harbor Cafe (harbor-cafe)" }))
  expect(within(row("Harbor Cafe")).getByRole("alert")).toHaveTextContent("Type an amount above 0, in dollars and cents.")
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
  expect(client).not.toHaveBeenCalled()
})

it("tells teams with the same name apart", async () => {
  stage.store.platform.teams.find((t) => t.slug === "old-mill")!.name = "Harbor Cafe"
  await openAdmin("ai-credits")
  expect(screen.getAllByText("Harbor Cafe").map((name) => name.closest("li")!.textContent)).toEqual([
    expect.stringContaining("harbor-cafe"), expect.stringContaining("old-mill"),
  ])
})

async function addToOldMill(failure: Error) {
  await openAdmin("ai-credits")
  client.mockRejectedValueOnce(failure)
  await userEvent.type(screen.getByLabelText("Credit to add to Old Mill (old-mill), in dollars"), "25")
  await userEvent.click(screen.getByRole("button", { name: "Add credit to Old Mill (old-mill)" }))
  await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Add credit" }))
}

it.each([
  ["the connection is lost", new TypeError("Failed to fetch")],
  ["the server gives no answer", new ApiError(503, { detail: "The server didn't answer. Try again." })],
])("doesn't say to try again when %s, as the credit may be there", async (_, failure) => {
  await addToOldMill(failure)
  expect(await screen.findByText("We don't know if the credit was added. Check the balance before you try again.")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})

it("shows the reason when the credit was refused", async () => {
  await addToOldMill(new ApiError(404, { detail: "That team is gone." }))
  expect(await screen.findByText("That team is gone.")).toBeInTheDocument()
  expect(router.refresh).not.toHaveBeenCalled()
})

it("says so when there are no teams", async () => {
  stage.store.platform.teams = []
  await openAdmin("ai-credits")
  expect(screen.getByText("No team has AI credit yet. Teams appear here once they exist.")).toBeInTheDocument()
})
