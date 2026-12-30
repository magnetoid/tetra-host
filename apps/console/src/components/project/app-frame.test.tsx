import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import AppHome from "@/app/(console)/projects/[project]/apps/[app]/page"
import AppTabPage from "@/app/(console)/projects/[project]/apps/[app]/[tab]/page"
import AppSettingsPage from "@/app/(console)/projects/[project]/apps/[app]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { AppAdded, Deployment } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { Redirected, router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

const search = (query: Record<string, string> = {}) => Promise.resolve(query)
const open = async (project: string, app: string, tab: string, query?: Record<string, string>) =>
  renderServer(await AppTabPage({ params: Promise.resolve({ project, app: encodeURIComponent(app), tab }), searchParams: search(query) }))
const settings = async (project: string, app: string, section: string) =>
  renderServer(await AppSettingsPage({ params: Promise.resolve({ project, app, section }), searchParams: search() }))
const nav = (name: string) => within(screen.getByRole("navigation", { name })).getAllByRole("link")
const leadsTo = (page: Promise<unknown>) => page.then(() => null, (e: unknown) => (e as Redirected).to)

async function installWiki() {
  await backend("/apps/install", { method: "POST", body: { slug: "ghost", name: "wiki", environment_id: "atlas-docs:production" } })
}

describe("the header", () => {
  it("says whose app it is, how it is and where it opens", async () => {
    await open("atlas-docs", "api", "deployments")
    expect(screen.getByRole("link", { name: "Atlas Docs" })).toHaveAttribute("href", "/projects/atlas-docs/overview")
    expect(screen.getByRole("heading", { level: 1, name: "api" })).toBeInTheDocument()
    expect(document.querySelector("header")).toHaveTextContent(/Live since \d+ \w+/)
    expect(screen.getByRole("link", { name: /Visit site/ })).toHaveAttribute("href", "https://api.apps.example")
    await waitFor(() => expect(document.title).toBe("api, Deployments | Atlas Docs | Tetra"))
  })

  it("leads to the project's other services", async () => {
    await open("atlas-docs", "api", "variables")
    await userEvent.click(screen.getByRole("button", { name: "Other services" }))
    const others = screen.getAllByRole("menuitem").map((l) => [l.textContent, l.getAttribute("href")])
    expect(others).toContainEqual(["web", "/projects/atlas-docs/apps/web/overview"])
    expect(others).toContainEqual(["cache", expect.stringMatching(/^\/projects\/atlas-docs\/databases\//)])
    expect(others.map(([name]) => name)).not.toContain("api")
  })

  it("has no such menu for the only service", async () => {
    await open("field-notes", "web", "overview")
    expect(screen.queryByRole("button", { name: "Other services" })).not.toBeInTheDocument()
  })

  it("deploys this app", async () => {
    await open("atlas-docs", "api", "variables")
    await userEvent.click(screen.getByRole("button", { name: "Deploy" }))
    expect(api).toHaveBeenCalledWith("/console/projects/atlas-docs/deploy", {
      method: "POST", body: { env: "production", app: "api" },
    })
  })

  it("has the tabs of an app from Git, each with its address", async () => {
    await open("atlas-docs", "web", "variables", { env: "staging" })
    expect(nav("App").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Overview", "/projects/atlas-docs/apps/web/overview?env=staging"],
      ["Deployments", "/projects/atlas-docs/apps/web/deployments?env=staging"],
      ["Logs", "/projects/atlas-docs/apps/web/logs?env=staging"],
      ["Domains", "/projects/atlas-docs/apps/web/domains?env=staging"],
      ["Variables", "/projects/atlas-docs/apps/web/variables?env=staging"],
      ["Settings", "/projects/atlas-docs/apps/web/settings?env=staging"],
    ])
    expect(nav("App").find((l) => l.getAttribute("aria-current"))).toHaveTextContent("Variables")
  })

  it("leads to the other environment's Overview, where the app may have another name", async () => {
    await open("harbor-cafe", "web", "variables")
    await userEvent.click(screen.getByRole("button", { name: "Environment: Production" }))
    expect(screen.getAllByRole("menuitem").map((i) => i.getAttribute("href"))).toEqual([
      "/projects/harbor-cafe/overview", "/projects/harbor-cafe/overview?env=new-menu",
    ])
  })
})

describe("Deploy", () => {
  const button = () => screen.getByRole("button", { name: "Deploy" })

  it("sends one request for two quick clicks, then opens the new deployment", async () => {
    let answer!: (d: Partial<Deployment>) => void
    api.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    await open("harbor-cafe", "web", "variables")
    await userEvent.dblClick(button())
    expect(button()).toBeDisabled()
    expect(api).toHaveBeenCalledTimes(1)
    answer({ id: "d99", app: "web" })
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/harbor-cafe/apps/web/deployments?id=d99"))
  })

  it("says why when it is refused", async () => {
    await backend("/console/projects/harbor-cafe/deploy", { method: "POST", body: {} })
    await open("harbor-cafe", "web", "variables")
    render(<Toaster />)
    await userEvent.click(button())
    expect(await screen.findByText("A deployment is already running.")).toBeInTheDocument()
    expect(button()).toBeEnabled()
  })
})

describe("an app that isn't from Git", () => {
  it("has no Deployments, and says why at its address", async () => {
    await installWiki()
    await open("atlas-docs", "wiki", "deployments")
    expect(nav("App").map((l) => l.textContent)).not.toContain("Deployments")
    expect(screen.getByText(/^Installed from a template\./)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Deploy" })).not.toBeInTheDocument()
  })

  it("has only the settings that make sense for it", async () => {
    await settings("old-journal", "web", "build")
    expect(nav("App settings").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Volumes", "/projects/old-journal/apps/web/settings/volumes"],
      ["Backups", "/projects/old-journal/apps/web/settings/backups"],
      ["Remove", "/projects/old-journal/apps/web/settings/remove"],
    ])
    expect(screen.getByText(/^Imported from another server\./)).toBeInTheDocument()
  })
})

it("shows the chosen settings of the app", async () => {
  await settings("atlas-docs", "api", "health-check")
  expect(nav("App settings").map((l) => l.textContent)).toEqual(["Git", "Build", "Health check", "Volumes", "Backups", "Remove"])
  expect(screen.getByDisplayValue("/ready")).toBeInTheDocument()
})

describe("addresses", () => {
  it("open the first tab, and the first settings that fit", async () => {
    const home = (project: string, app: string, query?: Record<string, string>) =>
      leadsTo(AppHome({ params: Promise.resolve({ project, app }), searchParams: search(query) }).then(renderServer))
    expect(await home("atlas-docs", "api", { env: "staging" })).toBe("/projects/atlas-docs/apps/api/overview?env=staging")
    vi.spyOn(console, "error").mockImplementation(() => {})
    expect(await leadsTo(open("atlas-docs", "api", "settings"))).toBe("/projects/atlas-docs/apps/api/settings/git")
    expect(await leadsTo(open("old-journal", "web", "settings"))).toBe("/projects/old-journal/apps/web/settings/volumes")
  })

  it("say what isn't there, with the way back", async () => {
    const shown = async (page: Promise<{ unmount: () => void }>, text: string, link: string, href: string) => {
      const { unmount } = await page
      expect(screen.getByText(text)).toBeInTheDocument()
      expect(screen.getByRole("link", { name: link })).toHaveAttribute("href", href)
      unmount()
    }
    await shown(open("atlas-docs", "gone", "variables", { env: "staging" }), "App not found.", "Go to Atlas Docs", "/projects/atlas-docs/overview?env=staging")
    // A database isn't an app.
    await shown(open("atlas-docs", "cache", "variables"), "App not found.", "Go to Atlas Docs", "/projects/atlas-docs/overview")
    await shown(open("atlas-docs", "web", "variables", { env: "gone" }), "This environment no longer exists.", "Go to Production", "/projects/atlas-docs/overview")
    await shown(open("nope", "web", "variables"), "Project not found.", "Go to Projects", "/projects")
    await shown(open("atlas-docs", "web", "nope"), "This page isn't available. Its plugin may be switched off.", "Go to Plugins", "/settings/plugins")
  })
})

it("opens an app that was just added", async () => {
  const { app } = await backend<AppAdded>("/console/projects/spring-campaign/apps", {
    method: "POST", body: { name: "Shop front", repository: "github.com/a/b", branch: "main" },
  })
  await open("spring-campaign", app, "deployments")
  expect(screen.getByRole("heading", { level: 1, name: app })).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: /Visit site/ })).not.toBeInTheDocument()
})
