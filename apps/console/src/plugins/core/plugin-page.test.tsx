import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, PluginState } from "@/contract/plugins"
import { ApiError } from "@/lib/errors"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"

import { PluginPage } from "./plugin-page"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const mocks = vi.hoisted(() => ({ here: vi.fn(), there: vi.fn(), capabilities: vi.fn() }))
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: mocks.here }))
vi.mock("@/lib/api-server", () => ({ api: mocks.there }))
vi.mock("@/lib/capabilities", () => ({ getCapabilities: mocks.capabilities }))

let store: Store
const ask = async (path: string, init: { method?: string; body?: unknown } = {}) => {
  const answer = handle(store, init.method ?? "GET", path, init.body, new Date())
  if (answer.status >= 400) throw new ApiError(answer.status, answer.body)
  return structuredClone(answer.body)
}
let role: string

beforeEach(() => {
  store = createStore(new Date())
  role = "owner"
  mocks.here.mockImplementation(ask)
  mocks.there.mockImplementation(ask)
  mocks.capabilities.mockImplementation(async () => {
    const all = (await ask("/meta/capabilities")) as Capabilities
    return { ...all, person: { ...all.person, role } }
  })
})

const open = async (plugin: string) => render(<>{await PluginPage({ plugin })}<Toaster /></>)

it("opens for every plugin", async () => {
  for (const { key, label } of ((await ask("/plugins")) as PluginState[]).filter((p) => !p.core)) {
    const { unmount } = await open(key)
    expect(screen.getByRole("heading", { level: 2, name: label })).toBeInTheDocument()
    expect(screen.getAllByRole("switch")).toHaveLength(1)
    unmount()
  }
})

it("shows the settings, saves what changed and says what was refused", async () => {
  await open("analytics")
  expect(screen.getByLabelText("Keep numbers for")).toHaveDisplayValue("90 days")
  await userEvent.selectOptions(screen.getByLabelText("Keep numbers for"), "30 days")
  await userEvent.type(screen.getByLabelText("Don't count visits from"), "office")
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("office isn't an IP address.")
  expect(store.pluginSettings.analytics).toBeUndefined()
  await userEvent.clear(screen.getByLabelText("Don't count visits from"))
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }))
  expect(await screen.findByText("Changes saved")).toBeInTheDocument()
  expect(store.pluginSettings.analytics).toEqual({ keep_days: "30" })
})

it("links to the plugin's own screens", async () => {
  await open("uptime")
  expect(screen.getByRole("link", { name: "Uptime" })).toHaveAttribute("href", "/settings/uptime")
})

it("says when there is nothing to set, or the plugin is off", async () => {
  const { unmount } = await open("errors")
  expect(screen.getByText(/has nothing to set besides its switch/)).toBeInTheDocument()
  unmount()
  await ask("/plugins/uptime", { method: "PUT", body: { enabled: false } })
  await open("uptime")
  expect(screen.getByText("Switch Uptime on to change its settings. They are kept while it is off.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument()
})

it("only shows them to a member", async () => {
  role = "member"
  await open("uptime")
  expect(screen.getByText("1 failed check")).toBeInTheDocument()
  expect(screen.getByText("Only owners and admins can change these.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument()
})
