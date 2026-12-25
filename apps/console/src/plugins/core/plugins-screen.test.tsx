import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, PluginState, Role } from "@/contract/plugins"
import { ApiError } from "@/lib/errors"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"
import { router } from "@/test/navigation"

import { PluginManager } from "./plugin-manager"

// Shop needs Stock.
vi.mock("@/sample/manifests", async (original) => {
  const real = await original<typeof import("@/sample/manifests")>()
  const { PAIR } = await import("@/sample/pair")
  return { ...real, MANIFESTS: [...real.MANIFESTS, ...PAIR] }
})
vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

let store: Store
const ask = <T,>(path: string, init: { method?: string; body?: unknown } = {}): T => {
  const answer = handle(store, init.method ?? "GET", path, init.body, new Date())
  if (answer.status >= 400) throw new ApiError(answer.status, answer.body)
  return structuredClone(answer.body) as T
}

beforeEach(() => {
  store = createStore(new Date())
  vi.clearAllMocks()
  api.mockImplementation(async (path: string, init: object) => ask(path, init))
})

function open(role: Role = "owner") {
  render(
    <>
      <PluginManager
        scope="team"
        plugins={ask<PluginState[]>("/plugins")}
        items={ask<Capabilities>("/meta/capabilities").items}
        role={role}
      />
      <Toaster />
    </>,
  )
}
const toggle = (name: string) => screen.getByRole("switch", { name })
const sent = () => api.mock.calls.map(([path, init]) => [path, (init as { body: unknown }).body])

it("has a switch for every plugin but not for the core", () => {
  open()
  expect(screen.getAllByRole("switch")).toHaveLength(15)
  expect(screen.queryByRole("switch", { name: "Core" })).not.toBeInTheDocument()
  expect(toggle("Analytics")).toBeChecked()
  expect(toggle("File storage")).not.toBeChecked()
})

it("switches a plugin off and offers to undo it", async () => {
  open()
  await userEvent.click(toggle("Analytics"))
  expect(await screen.findByText("Analytics is off. Its data is kept.")).toBeInTheDocument()
  expect(toggle("Analytics")).not.toBeChecked()
  expect(router.refresh).toHaveBeenCalled()
  await userEvent.click(screen.getByRole("button", { name: "Undo" }))
  await waitFor(() => expect(toggle("Analytics")).toBeChecked())
  expect(sent()).toEqual([["/plugins/analytics", { enabled: false }], ["/plugins/analytics", { enabled: true }]])
})

it("asks first when something stops, and sends nothing after Cancel", async () => {
  open()
  await userEvent.click(toggle("Uptime"))
  const dialog = screen.getByRole("alertdialog", { name: "Switch off Uptime?" })
  expect(dialog).toHaveTextContent("Checks and alerts stop until you switch it on again.")
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
  expect(api).not.toHaveBeenCalled()
  expect(toggle("Uptime")).toBeChecked()
  await userEvent.click(toggle("Uptime"))
  await userEvent.click(screen.getByRole("button", { name: "Switch off" }))
  await waitFor(() => expect(sent()).toEqual([["/plugins/uptime", { enabled: false }]]))
})

it("switches off what depends on a plugin together with it", async () => {
  open()
  await userEvent.click(toggle("Stock"))
  await userEvent.click(
    within(screen.getByRole("alertdialog", { name: "Shop needs Stock. Switch off both?" })).getByRole("button", {
      name: "Switch off both",
    }),
  )
  await waitFor(() => expect(sent()).toEqual([["/plugins/stock", { enabled: false, with: ["shop"] }]]))
  expect(toggle("Shop")).not.toBeChecked()
  await userEvent.click(await screen.findByRole("button", { name: "Undo" }))
  await waitFor(() => expect(toggle("Shop")).toBeChecked())
  expect(toggle("Stock")).toBeChecked()
})

it("switches on what a plugin needs first", async () => {
  store.off.add("stock").add("shop")
  open()
  await userEvent.click(toggle("Shop"))
  await userEvent.click(
    within(screen.getByRole("alertdialog", { name: "Shop needs Stock. Switch on both?" })).getByRole("button", {
      name: "Switch on both",
    }),
  )
  await waitFor(() =>
    expect(sent()).toEqual([["/plugins/stock", { enabled: true }], ["/plugins/shop", { enabled: true }]]),
  )
})

it("returns to the old position and says why when it fails", async () => {
  api.mockRejectedValue(new ApiError(503, { detail: "Server unavailable" }))
  open()
  await userEvent.click(toggle("Analytics"))
  expect(await screen.findByRole("alert")).toHaveTextContent("Server unavailable")
  expect(toggle("Analytics")).toBeChecked()
})

it("lets members look but not change", () => {
  open("member")
  expect(screen.getByText("Only owners and admins can change plugins.")).toBeInTheDocument()
  for (const s of screen.getAllByRole("switch")) expect(s).toBeDisabled()
})

it("shows in the map what the plugin under the pointer adds", async () => {
  open()
  const map = screen.getByRole("region", { name: "Your panel right now" })
  expect(map.querySelectorAll("[data-mine]")).toHaveLength(0)
  await userEvent.hover(screen.getByText("Checks your sites and alerts you when one is down"))
  expect([...map.querySelectorAll("[data-mine]")].map((e) => e.textContent)).toEqual(["Uptime", "Uptime", "Uptime"])
})

it("stays off when undoing fails", async () => {
  open()
  await userEvent.click(toggle("Analytics"))
  const undo = await screen.findByRole("button", { name: "Undo" })
  api.mockRejectedValue(new ApiError(503, { detail: "Server unavailable" }))
  await userEvent.click(undo)
  expect(await screen.findByRole("alert")).toHaveTextContent("Server unavailable")
  expect(toggle("Analytics")).not.toBeChecked()
})

/** Lets the test decide when each request is answered. */
function hold() {
  const waiting: (() => void)[] = []
  api.mockImplementation(async (path: string, init: object) => {
    await new Promise<void>((go) => waiting.push(go))
    return ask(path, init)
  })
  return waiting
}

it("saves two quick switches one after the other", async () => {
  const waiting = hold()
  open()
  await userEvent.click(toggle("Analytics"))
  await userEvent.click(toggle("Errors"))
  // Both move at once, but the second change is sent only when the first is saved.
  expect(toggle("Analytics")).not.toBeChecked()
  expect(toggle("Errors")).not.toBeChecked()
  expect(sent()).toEqual([["/plugins/analytics", { enabled: false }]])
  waiting[0]()
  await waitFor(() => expect(sent()).toHaveLength(2))
  expect(sent()[1]).toEqual(["/plugins/errors", { enabled: false }])
  expect(toggle("Errors")).not.toBeChecked()
  expect(router.refresh).not.toHaveBeenCalled()
  waiting[1]()
  await waitFor(() => expect(router.refresh).toHaveBeenCalledOnce())
  expect(toggle("Analytics")).not.toBeChecked()
  expect(toggle("Errors")).not.toBeChecked()
})

it("undoes only the one that failed", async () => {
  let refuse = () => {}
  api.mockImplementationOnce(
    () => new Promise((_, reject) => { refuse = () => reject(new ApiError(503, { detail: "Server unavailable" })) }),
  )
  open()
  await userEvent.click(toggle("Analytics"))
  await userEvent.click(toggle("Errors"))
  refuse()
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(sent()).toHaveLength(2)
  expect(toggle("Analytics")).toBeChecked()
  expect(toggle("Errors")).not.toBeChecked()
  expect(screen.getByRole("alert")).toHaveTextContent("Analytics wasn't changed. Server unavailable")
})

it("shows the server's reason when a plugin vanished", async () => {
  api.mockRejectedValue(new ApiError(404, { detail: "Plugin not found." }))
  open()
  await userEvent.click(toggle("Analytics"))
  expect(await screen.findByRole("alert")).toHaveTextContent("Analytics wasn't changed. Plugin not found.")
  expect(router.refresh).toHaveBeenCalled()
})

it("shows on the map what a plugin adds to a domain's page", () => {
  open()
  const map = within(screen.getByRole("region", { name: "Your panel right now" }))
  expect(map.getByRole("heading", { name: "On a domain" }).nextElementSibling).toHaveTextContent("DNSWeb")
})
