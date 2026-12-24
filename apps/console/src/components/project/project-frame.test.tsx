import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import ProjectHome from "@/app/(console)/projects/[project]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Deployment } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { Redirected, router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }) }))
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
      "Overview", "Deployments", "Activity", "Analytics", "Domains", "DNS", "Mail", "Security", "Variables", "Settings",
    ])
    expect(nav.getByRole("link", { current: "page" })).toHaveTextContent("Activity")
  })

  it("keeps the environment and the app", async () => {
    await open("atlas-docs", "activity", { env: "staging", app: "api" })
    expect(tabs()[1]).toBe("/projects/atlas-docs/deployments?env=staging&app=api")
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
    if (path.endsWith("cards/errors")) return Response.json({ count: 0, note: "", app: "web", dsn: "", issues: [] })
    if (path.endsWith("cards/uptime")) return Response.json({ checks: [{ name: "Shop", status: "up" }], outages: 0, since: null })
    if (path.endsWith("cards/logs")) return Response.json({ app: "web", note: "The app hasn't been live yet.", lines: [], errors: 0, checked: 0 })
    return Response.json(path.endsWith("capabilities") ? capabilities : path.endsWith("deployments") ? [] : project)
  }))
  await open("harbor-cafe", "overview")
  expect(screen.getByRole("heading", { name: "Services" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Visitors" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Uptime" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Errors" })).toBeInTheDocument()
  expect(screen.getByText("The app hasn't been live yet.")).toBeInTheDocument()
  expect(screen.queryByText(/couldn't be loaded/)).not.toBeInTheDocument()
})

describe("environment and app", () => {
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

  it.each(["deployments", "activity", "variables"])("offers a choice of app on %s", async (tab) => {
    await open("atlas-docs", tab, { app: "api" })
    expect(screen.getByRole("button", { name: "App: api" })).toBeInTheDocument()
  })

  it("offers no choice on Overview or with a single app", async () => {
    const { unmount } = await open("atlas-docs", "overview")
    expect(screen.queryByRole("button", { name: /^App:/ })).not.toBeInTheDocument()
    unmount()
    await open("harbor-cafe", "activity")
    expect(screen.queryByRole("button", { name: /^App:/ })).not.toBeInTheDocument()
  })

  it("uses the main app when the one in the address doesn't exist", async () => {
    await open("atlas-docs", "activity", { app: "gone" })
    expect(screen.getByRole("button", { name: "App: web" })).toBeInTheDocument()
  })
})

describe("Visit site and Deploy", () => {
  it("opens the address of the environment in a new tab", async () => {
    await open("harbor-cafe", "activity", { env: "new-menu" })
    const link = screen.getByRole("link", { name: /Visit site/ })
    expect(link).toHaveAttribute("href", "https://new-menu.harbor-cafe.example")
    expect(link).toHaveAttribute("target", "_blank")
  })

  it("hides both without an app, and Deploy for an imported one", async () => {
    const { unmount } = await open("spring-campaign", "overview")
    expect(screen.queryByRole("link", { name: /Visit site/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Deploy" })).not.toBeInTheDocument()
    unmount()
    await open("old-journal", "overview")
    expect(screen.getByRole("link", { name: /Visit site/ })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Deploy" })).not.toBeInTheDocument()
  })

  it("sends one request for two quick clicks, then opens the new deployment", async () => {
    let answer!: (d: Partial<Deployment>) => void
    api.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    await open("harbor-cafe", "variables")
    const button = screen.getByRole("button", { name: "Deploy" })
    await userEvent.dblClick(button)
    expect(button).toBeDisabled()
    expect(api).toHaveBeenCalledTimes(1)
    expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/deploy", {
      method: "POST", body: { env: "production", app: "web" },
    })
    answer({ id: "d99", app: "web" })
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/harbor-cafe/deployments?id=d99"))
  })

  it("names and deploys the picked app", async () => {
    await open("atlas-docs", "deployments", { app: "api" })
    await userEvent.click(screen.getByRole("button", { name: "Deploy api" }))
    expect(api.mock.calls[0][1].body).toEqual({ env: "production", app: "api" })
  })

  it("says why when it is refused", async () => {
    await backend("/console/projects/harbor-cafe/deploy", { method: "POST", body: {} })
    await open("harbor-cafe", "activity")
    await userEvent.click(screen.getByRole("button", { name: "Deploy" }))
    expect(await screen.findByText("A deployment is already running.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Deploy" })).toBeEnabled()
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

  it("asks for an app where a tab needs one", async () => {
    await open("spring-campaign", "deployments")
    expect(screen.getByText("Add an app to put this project online.")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "+ New" }))
    expect(screen.getByRole("menuitem", { name: /Database/ })).toHaveAttribute(
      "href", "/new/database?project=spring-campaign",
    )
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
    expect(await to(open("atlas-docs", "settings", { app: "api" }))).toBe("/projects/atlas-docs/settings/general?app=api")
  })
})

it("shows project settings sections that keep environment and app", async () => {
  await renderServer(
    await SectionPage({
      params: Promise.resolve({ project: "atlas-docs", section: "build" }),
      searchParams: Promise.resolve({ app: "api" }),
    }),
  )
  const nav = within(screen.getByRole("navigation", { name: "Project settings" }))
  expect(nav.getByRole("link", { current: "page" })).toHaveTextContent("Build")
  expect(nav.getByRole("link", { name: "Health check" })).toHaveAttribute(
    "href", "/projects/atlas-docs/settings/health-check?app=api",
  )
  expect(screen.getByRole("button", { name: "App: api" })).toBeInTheDocument()
})
