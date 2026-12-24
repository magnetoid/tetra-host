import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import AdminSectionPage from "@/app/(console)/admin/[section]/page"
import AdminPage from "@/app/(console)/admin/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, PluginState, Role } from "@/contract/plugins"
import { renderServer } from "@/test/render-server"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"

import { PlatformPluginsScreen } from "./platform-plugins-screen"

// Shop needs Stock.
vi.mock("@/sample/manifests", async (original) => {
  const real = await original<typeof import("@/sample/manifests")>()
  const { PAIR } = await import("@/sample/pair")
  return { ...real, MANIFESTS: [...real.MANIFESTS, ...PAIR] }
})
vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

let store: Store
let role: Role
let locked: string[]
beforeEach(() => {
  vi.clearAllMocks()
  store = createStore(new Date())
  role = "platform_admin"
  locked = []
  const ask = async (path: string, init: { method?: string; body?: unknown } = {}) => {
    const body = structuredClone(handle(store, init.method ?? "GET", path, init.body, new Date()).body)
    if (path === "/meta/capabilities") (body as Capabilities).person.role = role
    if (!path.startsWith("/admin/")) return body
    return (body as PluginState[]).map((p) => (locked.includes(p.key) ? { ...p, enabled: false, locked: true } : p))
  }
  client.mockImplementation(ask)
  server.mockImplementation(ask)
})

const open = async () => {
  await renderServer(await PlatformPluginsScreen())
  render(<Toaster />)
}
const toggle = (name: string) => screen.getByRole("switch", { name })
const section = (name: string) => AdminSectionPage({ params: Promise.resolve({ section: name }) })

it("asks before switching off for every team", async () => {
  await open()
  expect(screen.getByText("Switch off a plugin and it disappears for every team. Its data is kept.")).toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "Your panel right now" })).not.toBeInTheDocument()
  // Analytics pauses nothing, so a team isn't asked.
  await userEvent.click(toggle("Analytics"))
  const dialog = screen.getByRole("alertdialog", { name: "Switch off Analytics for every team?" })
  expect(client).not.toHaveBeenCalled()
  await userEvent.click(within(dialog).getByRole("button", { name: "Switch off" }))
  await waitFor(() => expect(toggle("Analytics")).not.toBeChecked())
})

it("sends the change to the platform's address", async () => {
  await open()
  await userEvent.click(toggle("Shop"))
  await userEvent.click(screen.getByRole("button", { name: "Switch off" }))
  await waitFor(() =>
    expect(client.mock.calls).toEqual([["/admin/plugins/shop", { method: "PUT", body: { enabled: false } }]]),
  )
})

it("says that others go for every team too", async () => {
  await open()
  await userEvent.click(toggle("Stock"))
  expect(
    screen.getByRole("alertdialog", { name: "Shop needs Stock. Switch off both for every team?" }),
  ).toBeInTheDocument()
})

it("can't change a plugin the server settings switched off", async () => {
  locked = ["shop"]
  await open()
  expect(toggle("Shop")).toBeDisabled()
  expect(toggle("Shop")).toHaveAccessibleDescription("Switched off in the server's settings.")
  expect(toggle("Stock")).toBeEnabled()
})

it("opens at the first section", async () => {
  await expect(AdminPage()).rejects.toThrow("Redirected to /admin/overview")
})

it("shows the section beside the list of sections", async () => {
  await renderServer(await section("plugins"))
  expect(screen.getByRole("heading", { level: 1, name: "Platform admin" })).toBeInTheDocument()
  expect(within(screen.getByRole("navigation", { name: "Platform admin" })).getByRole("link", { current: "page" })).toHaveTextContent("Plugins")
  expect(toggle("Shop")).toBeInTheDocument()
})

it.each(["owner", "admin", "member"] as const)("is closed to %s", async (other) => {
  role = other
  await renderServer(<>{await AdminPage()}{await section("plugins")}</>)
  expect(screen.getAllByText("Only platform admins can open this page.")).toHaveLength(2)
  expect(server).not.toHaveBeenCalledWith("/admin/plugins")
})

it("says so for a section that doesn't exist", async () => {
  await renderServer(await section("nope"))
  expect(screen.getByText("This page isn't available. Its plugin may be switched off.")).toBeInTheDocument()
})
