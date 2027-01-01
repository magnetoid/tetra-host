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

it("shows the accounts, and how many of their domains are in use", async () => {
  await openAdmin("cloudflare")
  const list = within(screen.getByRole("list", { name: "Cloudflare accounts" }))
  expect(list.getAllByRole("switch").map((s) => s.getAttribute("aria-checked"))).toEqual(["true", "true", "false"])
  expect(list.getByRole("switch", { name: "Northlight Studio" })).toHaveAccessibleDescription("14 domains, 4 in use")
  expect(list.getByRole("switch", { name: "Old agency" })).toHaveAccessibleDescription("23 domains, none in use")
})

it("says when it can't be told how many are in use", async () => {
  stage.store.cloudflareAccounts[2].in_use = null
  await openAdmin("cloudflare")
  expect(screen.getByRole("switch", { name: "Old agency" })).toHaveAccessibleDescription(/^23 domains\. How many are in use can't be told/)
})

it("switches one off", async () => {
  await openAdmin("cloudflare")
  await userEvent.click(screen.getByRole("switch", { name: "Northlight Studio" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(client).toHaveBeenLastCalledWith("/admin/cloudflare/accounts/cf-northlight", { method: "PUT", body: { on: false } })
  expect(await screen.findByText("The panel doesn't use Northlight Studio any more.")).toBeInTheDocument()
  expect(stage.store.cloudflareAccounts[1].on).toBe(false)
})

it("says why it couldn't", async () => {
  await openAdmin("cloudflare")
  stage.store.cloudflareAccounts = []
  await userEvent.click(screen.getByRole("switch", { name: "Harbor Cafe" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Cloudflare doesn't show an account like that.")
})
