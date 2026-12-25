import { act, fireEvent, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import AppTabPage from "@/app/(console)/projects/[project]/apps/[app]/[tab]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { Deployment } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"
import { renderServer, settled } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const chosen = vi.hoisted(() => ({ view: "" }))
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => (chosen.view ? { value: chosen.view } : undefined) }), headers: async () => new Headers(),
}))
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  chosen.view = "map"
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

const OVERVIEW = "/projects/harbor-cafe/overview"
const page = async (search: Record<string, string>, project = "harbor-cafe") =>
  TabPage({ params: Promise.resolve({ project, tab: "overview" }), searchParams: Promise.resolve(search) })
const cards = () => screen.findAllByRole("button", { name: /^Actions for / }, { timeout: 10_000 })
async function open(search: Record<string, string>, project?: string) {
  const shown = await renderServer(await page(search, project))
  await cards()
  return shown
}
const panel = (name: string) => screen.getByRole("complementary", { name })
const card = (name: string) => screen.getByRole("link", { name: new RegExp(`^${name}, `) })
const tab = (name: string) => within(screen.getByRole("navigation", { name: "App" })).getByRole("link", { name })

describe("what is open beside the map", () => {
  it("is a tab of the app", async () => {
    await open({ open: "app:web", tab: "variables" })
    expect(tab("Variables")).toHaveAttribute("aria-current", "page")
    expect(await within(panel("web")).findByText("DATABASE_URL")).toBeInTheDocument()
    expect(within(panel("web")).getByRole("link", { name: "Open the page" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/variables")
  })

  it("is the app's first tab when none is named", async () => {
    await open({ open: "app:web" })
    expect(tab("Overview")).toHaveAttribute("aria-current", "page")
  })

  it("is a section of its settings, or the first that fits it", async () => {
    const { unmount } = await open({ open: "app:web", tab: "settings/build" })
    const sections = () => within(screen.getByRole("navigation", { name: "App settings" }))
    expect(sections().getByRole("link", { name: "Build" })).toHaveAttribute("aria-current", "page")
    unmount()
    await open({ open: "app:web", tab: "settings" })
    expect(sections().getAllByRole("link")[0]).toHaveAttribute("aria-current", "page")
    expect(tab("Settings")).toHaveAttribute("aria-current", "page")
  })

  it("is one deployment and its log", async () => {
    const [failed] = await backend<Deployment[]>("/console/projects/field-notes/deployments?env=production&app=web")
    await open({ open: "app:web", tab: "deployments", id: failed.id }, "field-notes")
    expect(within(panel("web")).getByRole("heading", { name: failed.message ?? "" })).toBeInTheDocument()
  })

  it("is a database's page", async () => {
    await open({ open: "database:db-harbor" })
    expect(await within(panel("database")).findByRole("region", { name: "Backups" })).toBeInTheDocument()
  })

  it("says what is gone or switched off", async () => {
    const { unmount } = await open({ open: "app:gone" })
    expect(screen.getByText("This service is no longer here.")).toBeInTheDocument()
    unmount()
    await open({ open: "app:web", tab: "nothing" })
    expect(within(panel("web")).getByText(/plugin may be switched off/)).toBeInTheDocument()
  })

  it("shows the map to somebody who chose the list, since only it has a panel", async () => {
    chosen.view = "list"
    await open({ open: "app:web" })
    expect(panel("web")).toBeInTheDocument()
  })
})

describe("links in the panel", () => {
  it("stay beside the map when they lead to a service of the project", async () => {
    await open({ open: "app:web" })
    await userEvent.click(tab("Variables"))
    expect(router.push).toHaveBeenCalledWith(`${OVERVIEW}?open=app%3Aweb&tab=variables`, { scroll: false })
  })

  it.each([["ctrlKey"], ["metaKey"], ["shiftKey"]])("are left alone with %s", async (key) => {
    await open({ open: "app:web" })
    // jsdom can't go anywhere.
    addEventListener("click", (event) => event.preventDefault(), { once: true })
    fireEvent.click(tab("Variables"), { [key]: true })
    expect(router.push).not.toHaveBeenCalled()
  })

  it("lead to the service's own page from its name", async () => {
    await open({ open: "app:web" })
    addEventListener("click", (event) => event.preventDefault(), { once: true })
    await userEvent.click(within(panel("web")).getByRole("link", { name: "Open the page" }))
    expect(router.push).not.toHaveBeenCalledWith(expect.stringContaining("open="), expect.anything())
  })
})

describe("a deployment that is started", () => {
  it("from a card opens its log beside the map", async () => {
    await open({})
    await userEvent.click(screen.getByRole("button", { name: "Actions for web" }))
    await userEvent.click(await screen.findByRole("menuitem", { name: "Deploy" }))
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(
      expect.stringMatching(/^\/projects\/harbor-cafe\/overview\?open=app%3Aweb&tab=deployments&id=/), { scroll: false },
    ))
  })

  it("from the app's own page leads where it always did", async () => {
    await renderServer(await AppTabPage({
      params: Promise.resolve({ project: "harbor-cafe", app: "web", tab: "overview" }), searchParams: Promise.resolve({}),
    }))
    await userEvent.click(screen.getByRole("button", { name: "Deploy" }))
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/^\/projects\/harbor-cafe\/apps\/web\/deployments\?id=/)))
  })
})

describe("closing", () => {
  it("happens with Close and with Escape", async () => {
    await open({ open: "app:web" })
    await userEvent.click(within(panel("web")).getByRole("button", { name: "Close" }))
    expect(router.push).toHaveBeenLastCalledWith(`${OVERVIEW}?view=map`, { scroll: false })
    router.push.mockClear()
    act(() => tab("Variables").focus())
    await userEvent.keyboard("{Escape}")
    expect(router.push).toHaveBeenCalledWith(`${OVERVIEW}?view=map`, { scroll: false })
  })

  it("doesn't happen with the Escape of a dialog, a menu or a field", async () => {
    await open({ open: "app:web", tab: "settings/remove" })
    await userEvent.click(await within(panel("web")).findByRole("button", { name: "Remove app" }))
    await screen.findByRole("alertdialog")
    await userEvent.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    await userEvent.click(screen.getByRole("button", { name: "Actions for web" }))
    await screen.findByRole("menu")
    await userEvent.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull())
    expect(router.push).not.toHaveBeenCalled()
  })

  it("still happens with Escape after another tab was chosen, which the keyboard is not thrown out by", async () => {
    const { rerender } = await open({ open: "app:web" })
    act(() => tab("Variables").focus())
    rerender(await settled(await page({ open: "app:web", tab: "variables" })))
    await waitFor(() => expect(tab("Variables")).toHaveAttribute("aria-current", "page"))
    expect(panel("web").contains(document.activeElement)).toBe(true)
    await userEvent.keyboard("{Escape}")
    expect(router.push).toHaveBeenCalledWith(`${OVERVIEW}?view=map`, { scroll: false })
  })

  it("happens with Escape when nothing has the keyboard", async () => {
    await open({ open: "app:web" })
    act(() => (document.activeElement as HTMLElement).blur())
    await userEvent.keyboard("{Escape}")
    expect(router.push).toHaveBeenCalledWith(`${OVERVIEW}?view=map`, { scroll: false })
  })

  it("waits until a log no longer fills the screen", async () => {
    await open({ open: "app:web", tab: "logs" })
    const full = await within(panel("web")).findByRole("button", { name: "Full screen" })
    await userEvent.click(full)
    await userEvent.keyboard("{Escape}")
    expect(router.push).not.toHaveBeenCalled()
    await userEvent.keyboard("{Escape}")
    expect(router.push).toHaveBeenCalledWith(`${OVERVIEW}?view=map`, { scroll: false })
  })

  it("isn't needed to go on when the open database was removed", async () => {
    const { rerender } = await open({ open: "database:db-harbor" })
    await backend("/console/projects/harbor-cafe/services/db-harbor?confirm=database&env=production", { method: "DELETE" })
    rerender(await settled(await page({ open: "database:db-harbor" })))
    expect(await screen.findByText("This service is no longer here.")).toBeInTheDocument()
    expect(panel("Database")).toBeInTheDocument()
    expect(card("web")).toBeInTheDocument()
  })

  it("puts the keyboard back on the card", async () => {
    const { rerender } = await open({ open: "app:web" })
    act(() => tab("Variables").focus())
    rerender(await settled(await page({})))
    await waitFor(() => expect(screen.getByRole("link", { name: /^web,/ })).toHaveFocus())
  })
})

describe("Activity", () => {
  it("lists the newest changes on the map, and closes", async () => {
    await open({})
    await userEvent.click(screen.getByRole("button", { name: "Activity" }))
    const list = await screen.findByRole("region", { name: "Activity" })
    expect((await within(list).findAllByRole("listitem")).length).toBeGreaterThan(0)
    expect(api).toHaveBeenCalledWith("/console/activity?project=harbor-cafe&limit=10")
    expect(within(list).getByRole("link", { name: "All activity" })).toHaveAttribute("href", "/projects/harbor-cafe/activity")
    await userEvent.click(screen.getByRole("button", { name: "Activity" }))
    expect(screen.queryByRole("region", { name: "Activity" })).toBeNull()
  })
})
