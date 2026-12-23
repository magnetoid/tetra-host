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

const rows = () => within(screen.getByRole("list", { name: "Plans" })).getAllByRole("listitem")
const type = async (label: string, text: string) => {
  await userEvent.clear(screen.getByLabelText(label))
  await userEvent.type(screen.getByLabelText(label), text)
}

it("lists plans, with the archived ones to read only", async () => {
  await openAdmin("plans")
  const [starter, pro, legacy] = rows()
  expect(starter).toHaveTextContent("Starter")
  expect(starter).toHaveTextContent("$9.00")
  expect(starter).toHaveTextContent("3 apps, 5 domains, 5 mailboxes")
  expect(pro).toHaveTextContent("Pro")
  expect(legacy).toHaveTextContent("Archived")
  expect(legacy).toHaveTextContent("1 app, 1 domain, no mailboxes")
  expect(within(legacy).queryByRole("button")).not.toBeInTheDocument()
})

it("adds a plan", async () => {
  await openAdmin("plans")
  await userEvent.click(screen.getByRole("button", { name: "New plan" }))
  for (const [label, text] of [
    ["Key", "team"], ["Name", "Team"], ["Price", "49"], ["Apps", "5"], ["Domains", "10"], ["Mailboxes", "10"],
    ["Mail storage (MB)", "10240"], ["vCPU", "4"], ["Memory (MB)", "4096"], ["Disk (MB)", "20480"], ["Order in lists", "15"],
  ]) await type(label, text)
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(client).toHaveBeenCalledWith("/plans", {
    method: "POST", body: expect.objectContaining({ key: "team", price_cents: 4900, cpu_millicores: 4000, sort_order: 15 }),
  })
  expect(await screen.findByText("Team added")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument()
})

it("changes a plan but not its key", async () => {
  await openAdmin("plans")
  await userEvent.click(screen.getByRole("button", { name: "Change Starter" }))
  expect(screen.queryByLabelText("Key")).not.toBeInTheDocument()
  await type("Apps", "5")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  const [path, init] = client.mock.calls.at(-1)!
  expect([path, init.method]).toEqual(["/plans/p-starter", "PATCH"])
  expect(init.body).toMatchObject({ max_apps: 5, name: "Starter" })
  expect(init.body).not.toHaveProperty("key")
  expect(await screen.findByText("Starter saved")).toBeInTheDocument()
})

it("says what is wrong, and keeps what was typed", async () => {
  await openAdmin("plans")
  await userEvent.click(screen.getByRole("button", { name: "Change Starter" }))
  await type("Apps", "many")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Apps must be a number, 0 or more.")
  expect(client).not.toHaveBeenCalled()
  // This one only the backend knows.
  await type("Apps", "9")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("9 apps need 4.5 vCPU, and this plan has 2.5."))
  expect(screen.getByLabelText("Apps")).toHaveValue("9")
})

it("goes back to where you were when the form closes", async () => {
  await openAdmin("plans")
  await userEvent.click(screen.getByRole("button", { name: "Change Pro" }))
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }))
  expect(screen.getByRole("button", { name: "Change Pro" })).toHaveFocus()
  await userEvent.click(screen.getByRole("button", { name: "Change Pro" }))
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(screen.getByRole("button", { name: "Change Pro" })).toHaveFocus())
  await userEvent.click(screen.getByRole("button", { name: "New plan" }))
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }))
  expect(screen.getByRole("button", { name: "New plan" })).toHaveFocus()
})

it("keeps the plan new teams start on", async () => {
  await openAdmin("plans")
  const [starter, pro] = rows()
  expect(starter).toHaveTextContent("New teams start on this plan")
  expect(within(starter).queryByRole("button", { name: "Archive Starter" })).not.toBeInTheDocument()
  expect(within(pro).getByRole("button", { name: "Archive Pro" })).toBeInTheDocument()
  expect(pro).not.toHaveTextContent("New teams start on this plan")
})

it("asks before archiving", async () => {
  await openAdmin("plans")
  await userEvent.click(screen.getByRole("button", { name: "Archive Pro" }))
  const asked = within(screen.getByRole("alertdialog", { name: "Archive Pro?" }))
  expect(asked.getByText("It can't be brought back here.")).toBeInTheDocument()
  expect(client).not.toHaveBeenCalled()
  await userEvent.click(asked.getByRole("button", { name: "Archive" }))
  expect(client).toHaveBeenCalledWith("/plans/p-pro/archive", { method: "POST" })
  expect(await screen.findByText("Pro archived")).toBeInTheDocument()
})

it("says what to do when there are none", async () => {
  stage.store.platform.plans = []
  await openAdmin("plans")
  expect(screen.getByText("No plans yet. Add one so that new teams have limits.")).toBeInTheDocument()
})

it("is gone when Usage is off for everyone", async () => {
  stage.store.offEverywhere.add("usage")
  await openAdmin("plans")
  expect(screen.getByText("This page isn't available. Its plugin may be switched off.")).toBeInTheDocument()
  expect(server.mock.calls.map(([path]) => path)).not.toContain("/plans?include_archived=true")
})
