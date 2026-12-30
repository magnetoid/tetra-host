import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import ProjectHome from "@/app/(console)/projects/[project]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { Redirected } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }), headers: async () => new Headers() }))
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

async function open(project: string, tab: string, search: Record<string, string> = {}) {
  const page = await TabPage({ params: Promise.resolve({ project, tab }), searchParams: Promise.resolve(search) })
  return renderServer(<>{page}<Toaster /></>)
}
const tabs = () =>
  within(screen.getByRole("navigation", { name: "Project" })).getAllByRole("link").map((l) => l.getAttribute("href"))

describe("tabs", () => {
  it("shows them all and marks the open one", async () => {
    await open("harbor-cafe", "activity")
    const nav = within(screen.getByRole("navigation", { name: "Project" }))
    expect(nav.getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Overview", "Activity", "Analytics", "DNS", "Mail", "Security", "Settings",
    ])
    expect(nav.getByRole("link", { current: "page" })).toHaveTextContent("Activity")
  })

  it("keeps the environment", async () => {
    await open("atlas-docs", "activity", { env: "staging" })
    expect(tabs()[2]).toBe("/projects/atlas-docs/analytics?env=staging")
  })

  it("says so when the tab's plugin is off", async () => {
    await backend("/plugins/analytics", { method: "PUT", body: { enabled: false } })
    await open("harbor-cafe", "analytics")
    expect(tabs()).not.toContain("/projects/harbor-cafe/analytics")
    expect(screen.getByText("This page isn't available. Its plugin may be switched off.")).toBeInTheDocument()
  })
})

it("shows the cards from a real backend", async () => {
  const [capabilities, project] = await Promise.all([backend("/meta/capabilities"), backend("/console/projects/harbor-cafe")])
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const path = new URL(url).pathname
    if (path.endsWith("cards/visitors")) return Response.json({ total: 12, days: [5, 7], note: "" })
    if (path.endsWith("cards/uptime")) return Response.json({ checks: [{ name: "Shop", status: "up" }], outages: 0, since: null })
    if (path.endsWith("cards/logs")) return Response.json({ app: "web", note: "The app hasn't been live yet.", lines: [], errors: 0, checked: 0 })
    return Response.json(path.endsWith("capabilities") ? capabilities : path.endsWith("deployments") ? [] : project)
  }))
  await open("harbor-cafe", "overview", { view: "list" })
  expect(screen.getByRole("heading", { name: "Services" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Visitors" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Uptime" })).toBeInTheDocument()
  expect(screen.getByText("The app hasn't been live yet.")).toBeInTheDocument()
  expect(screen.queryByText(/couldn't be loaded/)).not.toBeInTheDocument()
})

describe("environment", () => {
  it("lists production, others, then previews, and keeps the tab", async () => {
    await open("harbor-cafe", "activity")
    await userEvent.click(screen.getByRole("button", { name: "Environment: Production" }))
    const items = screen.getAllByRole("menuitem")
    expect(items.map((i) => [i.textContent, i.getAttribute("href")])).toEqual([
      ["Production", "/projects/harbor-cafe/activity"],
      ["new-menu (preview)", "/projects/harbor-cafe/activity?env=new-menu"],
    ])
    expect(items[0]).toHaveAttribute("aria-current", "true")
  })
})

describe("Visit site", () => {
  it("opens the address of the environment in a new tab", async () => {
    await open("harbor-cafe", "activity", { env: "new-menu" })
    const link = screen.getByRole("link", { name: /Visit site/ })
    expect(link).toHaveAttribute("href", "https://new-menu.harbor-cafe.example")
    expect(link).toHaveAttribute("target", "_blank")
  })

  it("isn't there without an app", async () => {
    await open("spring-campaign", "overview")
    expect(screen.queryByRole("link", { name: /Visit site/ })).not.toBeInTheDocument()
  })
})

describe("addresses that lead nowhere", () => {
  it("links to Projects for an unknown project", async () => {
    await open("nope", "activity", { env: "staging" })
    expect(screen.getByText("Project not found.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Go to Projects" })).toHaveAttribute("href", "/projects")
  })

  it("links to Production for an environment that is gone", async () => {
    await open("harbor-cafe", "activity", { env: "gone" })
    expect(screen.getByText("This environment no longer exists.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Go to Production" })).toHaveAttribute("href", "/projects/harbor-cafe/activity")
  })

  it("opens Overview and General by default", async () => {
    const to = async (page: Promise<unknown>) =>
      page.then(() => null, (e: unknown) => (e as Redirected).to)
    expect(
      await to(ProjectHome({
        params: Promise.resolve({ project: "atlas-docs" }), searchParams: Promise.resolve({ env: "staging" }),
      })),
    ).toBe("/projects/atlas-docs/overview?env=staging")
    vi.spyOn(console, "error").mockImplementation(() => {})
    expect(await to(open("atlas-docs", "settings", { env: "staging" }))).toBe("/projects/atlas-docs/settings/general?env=staging")
  })
})

it("shows project settings sections that keep the environment", async () => {
  await renderServer(
    await SectionPage({
      params: Promise.resolve({ project: "atlas-docs", section: "general" }),
      searchParams: Promise.resolve({ env: "staging" }),
    }),
  )
  const nav = within(screen.getByRole("navigation", { name: "Project settings" }))
  expect(nav.getByRole("link", { current: "page" })).toHaveTextContent("General")
  expect(nav.getByRole("link", { name: "Backups" })).toHaveAttribute("href", "/projects/atlas-docs/settings/backups?env=staging")
})

it("leads old links to the app they were about", async () => {
  const to = (page: Promise<unknown>) => page.then(() => null, (e: unknown) => (e as Redirected).to)
  vi.spyOn(console, "error").mockImplementation(() => {})
  expect(await to(open("atlas-docs", "deployments", { env: "staging", app: "api", id: "d12" })))
    .toBe("/projects/atlas-docs/apps/api/deployments?env=staging&id=d12")
  expect(await to(open("spring-campaign", "deployments"))).toBe("/projects/spring-campaign/overview")
  expect(await to(SectionPage({
    params: Promise.resolve({ project: "atlas-docs", section: "build" }), searchParams: Promise.resolve({ app: "api" }),
  }).then(renderServer))).toBe("/projects/atlas-docs/apps/api/settings/build")
})

describe("the menu of other projects", () => {
  const items = () => screen.getAllByRole("menuitem").map((l) => [l.textContent, l.getAttribute("href")])
  const press = () => userEvent.click(screen.getByRole("button", { name: "Other projects" }))

  it("is read when it is opened, and keeps the tab", async () => {
    await open("harbor-cafe", "analytics")
    expect(api).not.toHaveBeenCalled()
    await press()
    expect(api).toHaveBeenCalledExactlyOnceWith("/console/projects")
    await screen.findByRole("menuitem", { name: "Atlas Docs" })
    expect(items()).toContainEqual(["Atlas Docs", "/projects/atlas-docs/analytics"])
    expect(items().map(([name]) => name)).not.toContain("Harbor Cafe")
    expect(items().at(-1)).toEqual(["All projects", "/projects"])
  })

  it("says so when they can't be read", async () => {
    api.mockRejectedValue(new Error("offline"))
    await open("harbor-cafe", "overview")
    await press()
    expect(await screen.findByRole("menuitem", { name: "The projects couldn't be loaded." })).toHaveAttribute("aria-disabled", "true")
    expect(items().slice(1)).toEqual([["All projects", "/projects"]])
  })

  it("says so when there are none", async () => {
    api.mockResolvedValue([{ slug: "harbor-cafe", name: "Harbor Cafe" }])
    await open("harbor-cafe", "overview")
    await press()
    expect(await screen.findByText("No other projects yet.")).toBeInTheDocument()
  })
})
