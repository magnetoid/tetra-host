import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { AddonZones } from "@/contract/addons"
import type { Capabilities, Role } from "@/contract/plugins"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

let store: Store
let role: Role
let canBuy: boolean
beforeEach(() => {
  vi.clearAllMocks()
  store = createStore(new Date())
  role = "owner"
  canBuy = true
  const ask = async (path: string, init: { method?: string; body?: unknown } = {}) => {
    const answer = handle(store, init.method ?? "GET", path, init.body, new Date())
    if (answer.status >= 400) {
      const { ApiError } = await import("@/lib/errors")
      throw new ApiError(answer.status, answer.body)
    }
    const body = structuredClone(answer.body)
    if (path === "/meta/capabilities") (body as Capabilities).person.role = role
    if (path === "/cloudflare/zones") (body as AddonZones).can_buy = canBuy
    return body
  }
  client.mockImplementation(ask)
  server.mockImplementation(ask)
})

const open = async () => {
  await renderServer(await SettingsPage({ params: Promise.resolve({ section: "add-ons" }) }))
  render(<Toaster />)
}
const zone = (name: string) => screen.getByRole("listitem", { name })

it("lists each zone with its plan and the services turned on", async () => {
  await open()
  expect(within(zone("harborcafe.example")).getByText("Pro plan, $20 a month")).toBeInTheDocument()
  expect(within(zone("harborcafe.example")).getByText("Argo Smart Routing")).toBeInTheDocument()
  expect(within(zone("northlight.example")).getByText("Free plan")).toBeInTheDocument()
  expect(within(zone("northlight.example")).getByText("No services turned on.")).toBeInTheDocument()
})

it("changes a plan after saying what is billed", async () => {
  await open()
  const northlight = within(zone("northlight.example"))
  await userEvent.click(northlight.getByRole("button", { name: "Change plan" }))
  const plans = within(await northlight.findByRole("list", { name: "Plans for northlight.example" }))
  expect(plans.getByText("Enterprise")).toBeInTheDocument()
  expect(plans.getByText("Ask the platform's team")).toBeInTheDocument()
  await userEvent.click(plans.getByRole("button", { name: "Choose Business" }))
  const asking = await screen.findByRole("alertdialog")
  expect(within(asking).getByText("Move northlight.example to Business?")).toBeInTheDocument()
  expect(within(asking).getByText("Cloudflare bills $200 a month for it from now on, through this platform.")).toBeInTheDocument()
  await userEvent.click(within(asking).getByRole("button", { name: "Change plan" }))
  expect(await screen.findByText("northlight.example is on Business now.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/cloudflare/zones/z-northlight/subscription", {
    method: "POST", body: { rate_plan_id: "business", frequency: "monthly" },
  })
  expect(within(zone("northlight.example")).getByText("Business plan, $200 a month")).toBeInTheDocument()
})

it("turns on a service after saying how it is billed", async () => {
  await open()
  const northlight = within(zone("northlight.example"))
  await userEvent.selectOptions(northlight.getByLabelText("Service for northlight.example"), "workers")
  await userEvent.click(northlight.getByRole("button", { name: "Turn on" }))
  const asking = await screen.findByRole("alertdialog")
  expect(within(asking).getByText("The platform's team sets Workers up and tells you its price. Nothing is billed before then.")).toBeInTheDocument()
  await userEvent.click(within(asking).getByRole("button", { name: "Ask for it" }))
  expect(await screen.findByText("Workers is asked for on northlight.example.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/cloudflare/zones/z-northlight/services/workers/activate", { method: "POST" })
  expect(within(zone("northlight.example")).getByText("Workers")).toBeInTheDocument()
})

it("says when nothing can be bought here, and offers nothing", async () => {
  canBuy = false
  await open()
  expect(screen.getByText("Plans and services can't be bought here yet. Ask the platform's team.")).toBeInTheDocument()
  expect(within(zone("northlight.example")).queryByRole("button")).not.toBeInTheDocument()
})

it("shows a member the plans but no button", async () => {
  role = "member"
  await open()
  expect(within(zone("harborcafe.example")).getByText("Pro plan, $20 a month")).toBeInTheDocument()
  expect(within(zone("northlight.example")).queryByRole("button")).not.toBeInTheDocument()
  expect(within(zone("northlight.example")).queryByRole("combobox")).not.toBeInTheDocument()
})
