import { existsSync } from "node:fs"

import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import NewPage from "@/app/(console)/new/[item]/page"
import type { MarketplaceEntry, MarketplaceList } from "@/contract/templates"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { place, Redirected } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { AppShelf } from "./app-shelf"
import { InstallForm } from "./install-form"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const person = vi.hoisted(() => ({ role: undefined as string | undefined }))
vi.mock("@/lib/capabilities", async (original) => {
  const real = await original<typeof import("@/lib/capabilities")>()
  return {
    ...real,
    getCapabilities: async () => {
      const found = await real.getCapabilities()
      return person.role ? { ...found, person: { ...found.person, role: person.role } } : found
    },
  }
})

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  person.role = undefined
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.unstubAllEnvs()
  window.history.replaceState(null, "", "/")
})

const goTo = (search: Record<string, string>) => {
  place.search = new URLSearchParams(search).toString()
  window.history.replaceState(null, "", `/marketplace?${place.search}`)
}
const open = async (search: Record<string, string> = {}) => {
  goTo(search)
  await renderServer(await MenuPage({ params: Promise.resolve({ menu: "marketplace" }), searchParams: Promise.resolve(search) }))
}
const cards = (list = "All apps") => within(screen.getByRole("list", { name: list })).getAllByRole("link").map((a) => a.textContent)

it("finds an app by its name or what it does, and by category, and keeps both in the address", async () => {
  await open({ project: "harbor-cafe" })
  expect(cards()).toHaveLength(12)
  expect(cards("Popular")).toEqual(["Ghost", "n8n", "WordPress"])
  // What it does is read out with its name.
  expect(within(screen.getByRole("list", { name: "All apps" })).getByRole("link", { name: "Ghost" }))
    .toHaveAccessibleDescription("A publishing platform for a blog or a newsletter.")
  await userEvent.type(screen.getByLabelText("Search apps"), "blog")
  expect(cards("Apps found")).toEqual(["Ghost", "WordPress"])
  expect(screen.queryByRole("list", { name: "Popular" })).not.toBeInTheDocument()
  expect(window.location.search).toBe("?project=harbor-cafe&search=blog")
  await userEvent.clear(screen.getByLabelText("Search apps"))
  await userEvent.click(screen.getByRole("button", { name: "Monitoring" }))
  expect(cards("Apps found")).toEqual(["Gatus", "Grafana", "Uptime Kuma"])
  expect(window.location.search).toBe("?project=harbor-cafe&category=Monitoring")
  await userEvent.click(screen.getByRole("button", { name: "All" }))
  expect(cards()).toHaveLength(12)
  await userEvent.type(screen.getByLabelText("Search apps"), "xyz")
  expect(screen.getByText("No app matches. Try other words or another category.")).toBeInTheDocument()
})

it("opens the same list again after Back, and an app keeps where the person came from", async () => {
  await open({ project: "atlas-docs", env: "staging", search: "blog", category: "Websites" })
  expect(screen.getByLabelText("Search apps")).toHaveValue("blog")
  expect(screen.getByRole("button", { name: "Websites" })).toHaveAttribute("aria-pressed", "true")
  expect(screen.getByRole("link", { name: "Ghost" }))
    .toHaveAttribute("href", "/marketplace?project=atlas-docs&env=staging&search=blog&category=Websites&app=ghost")
  cleanup()
})

it("shows an app in a window over the list, which closes back to the same list", async () => {
  await open({ project: "atlas-docs", search: "blog", app: "ghost" })
  const shown = screen.getByRole("dialog", { name: "Ghost" })
  expect(shown).toHaveAccessibleDescription("A publishing platform for a blog or a newsletter.")
  expect(within(screen.getByRole("list", { name: "Apps found", hidden: true })).getAllByRole("link", { hidden: true })).toHaveLength(2)
  await userEvent.click(within(shown).getByRole("button", { name: "Close" }))
  expect(window.location.search).toBe("?project=atlas-docs&search=blog")
})

it("starts anew when Marketplace in the menu is clicked after a search", async () => {
  const { categories, apps } = await backend<MarketplaceList>("/marketplace")
  goTo({ project: "atlas-docs" })
  const { rerender } = render(<AppShelf categories={categories} apps={apps} />)
  await userEvent.type(screen.getByLabelText("Search apps"), "blog ")
  await userEvent.click(screen.getByRole("button", { name: "Websites" }))
  // The address that was written comes back. The space at the end stays.
  goTo({ project: "atlas-docs", search: "blog", category: "Websites" })
  rerender(<AppShelf categories={categories} apps={apps} />)
  expect(screen.getByLabelText("Search apps")).toHaveValue("blog ")
  // The page stays where it is when only what follows "?" changes.
  goTo({})
  rerender(<AppShelf categories={categories} apps={apps} />)
  expect(screen.getByLabelText("Search apps")).toHaveValue("")
  expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true")
  expect(cards()).toHaveLength(12)
})

it("shows sixty at a time", async () => {
  const apps = Array.from({ length: 130 }, (_, i): MarketplaceEntry => (
    { id: `a${i}`, name: `App ${i}`, description: "", category: "AI", tags: [], logo: "", popular: false }))
  place.search = ""
  await renderServer(<AppShelf categories={["AI"]} apps={apps} />)
  expect(cards()).toHaveLength(60)
  await userEvent.click(screen.getByRole("button", { name: "Show more" }))
  await userEvent.click(screen.getByRole("button", { name: "Show more" }))
  expect(cards()).toHaveLength(130)
  expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument()
})

it("shows the logos that come with the console", async () => {
  await open()
  expect(screen.getAllByRole("link", { name: "Ghost" })[0].closest("li")!.querySelector("img")).toHaveAttribute("src", "/catalog/logos/ghost.svg")
  expect([...document.querySelectorAll("li img")].filter((i) => !existsSync(`public${i.getAttribute("src")}`))).toEqual([])
})

it("says what an app is made of, for the kind that is chosen", async () => {
  await open({ app: "wordpress", project: "harbor-cafe" })
  expect(screen.getByRole("dialog", { name: "WordPress" })).toBeInTheDocument()
  expect(screen.getByRole("radio", { name: "With MariaDB, recommended" })).toBeChecked()
  const about = () => [...document.querySelectorAll("dd")].map((d) => d.textContent)
  expect(about()).toEqual([
    "WordPress (newest when installed), MariaDB 11", "Up to 1.0 GB for all parts", "Nothing besides its address", "Coolify, Apache 2.0", "Documentation",
  ])
  await userEvent.click(screen.getByRole("radio", { name: "With a database of your own" }))
  expect(about().slice(0, 2)).toEqual(["WordPress (newest when installed)", "Up to 512 MB"])
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")[0][1].body)
    .toEqual({ slug: "wordpress-without-database", name: "wordpress", domain: null, wait: false, environment_id: "harbor-cafe:production" })
})

it("says before the installation which ports of the server an app opens", async () => {
  await open({ app: "node-red" })
  expect(screen.getByText("Port 1883. Only one app on the server can have it.")).toBeInTheDocument()
  expect(screen.queryByRole("radio")).not.toBeInTheDocument()
})

it("installs into the environment it was opened from, and shows how it goes", async () => {
  await open({ project: "atlas-docs", env: "staging", app: "ghost" })
  expect(screen.getByText("Goes to Atlas Docs, Staging.")).toBeInTheDocument()
  expect(screen.getByLabelText("Name")).toHaveValue("ghost")
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "docs-blog")
  await userEvent.dblClick(screen.getByRole("button", { name: "Install" }))
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")).toEqual([
    ["/apps/install", { method: "POST", body: { slug: "ghost", name: "docs-blog", domain: null, wait: false, environment_id: "atlas-docs:staging" } }],
  ])
  expect(await screen.findByText("Installing Ghost…")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Open project" })).toHaveAttribute("href", "/projects/atlas-docs/overview?env=staging")
  expect(screen.getByText("You can close this window. The installation goes on.")).toBeInTheDocument()
  expect(screen.queryByLabelText("Name")).not.toBeInTheDocument()
})

it("shows a taken name as the backend says it", async () => {
  await open({ project: "harbor-cafe", app: "ghost" })
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "shared")
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The name 'shared' is taken. Choose another name.")
})

it("asks for a project when opened from outside one", async () => {
  await open({ app: "ghost" })
  expect(screen.getByRole("button", { name: "Install" })).toBeDisabled()
  await userEvent.selectOptions(screen.getByLabelText("Project"), "harbor-cafe")
  await waitFor(() => expect(screen.getByLabelText("Environment")).toHaveValue("harbor-cafe:production"))
  expect(screen.getByRole("button", { name: "Install" })).toBeEnabled()
})

it("makes a new project for an app", async () => {
  await open({ app: "ghost" })
  await userEvent.selectOptions(screen.getByLabelText("Project"), "New project")
  const name = screen.getByLabelText("Name of the new project")
  expect(name).toHaveValue("Ghost")
  await userEvent.clear(name)
  expect(screen.getByRole("button", { name: "Install" })).toBeDisabled()
  await userEvent.type(name, "My Blog")
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")).toEqual([
    ["/apps/install", { method: "POST", body: { slug: "ghost", name: "ghost", domain: null, wait: false, new_project: "My Blog" } }],
  ])
  expect(await screen.findByRole("link", { name: "Open project" })).toHaveAttribute("href", "/projects/my-blog/overview")
  expect((await backend<{ slug: string; name: string }[]>("/console/projects")).find((p) => p.slug === "my-blog")?.name).toBe("My Blog")
})

it("goes back to a project that exists after all", async () => {
  await open({ app: "ghost" })
  await userEvent.selectOptions(screen.getByLabelText("Project"), "New project")
  await userEvent.selectOptions(screen.getByLabelText("Project"), "harbor-cafe")
  await waitFor(() => expect(screen.getByLabelText("Environment")).toHaveValue("harbor-cafe:production"))
  expect(screen.queryByLabelText("Name of the new project")).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  expect(api.mock.calls.filter(([, init]) => init?.method === "POST")[0][1].body)
    .toEqual({ slug: "ghost", name: "ghost", domain: null, wait: false, environment_id: "harbor-cafe:production" })
})

it("says where to look when a new project gave no answer in time", async () => {
  await open({ app: "ghost" })
  await userEvent.selectOptions(screen.getByLabelText("Project"), "New project")
  api.mockRejectedValueOnce(new ApiError(503, { detail: "The server didn't answer. Try again.", code: "no_answer" }))
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  const problem = await screen.findByRole("alert")
  expect(within(problem).getByRole("link", { name: "Projects" })).toHaveAttribute("href", "/projects")
})

it("asks a team without projects only for the name of its first", async () => {
  render(<InstallForm slug="ghost" startName="ghost" title="Ghost" projects={[]} onBegun={() => {}} />)
  expect(screen.queryByLabelText("Project")).not.toBeInTheDocument()
  expect(screen.getByLabelText("Name of the new project")).toHaveValue("Ghost")
  expect(screen.getByRole("button", { name: "Install" })).toBeEnabled()
})

it("doesn't call it failed when no answer came in time, since it may be starting", async () => {
  await open({ project: "harbor-cafe", app: "ghost" })
  api.mockRejectedValueOnce(new ApiError(503, { detail: "The server didn't answer. Try again.", code: "no_answer" }))
  await userEvent.click(screen.getByRole("button", { name: "Install" }))
  const problem = await screen.findByRole("alert")
  expect(problem).toHaveTextContent("No answer came yet. It may still be starting. Look in Overview before you try again.")
  expect(within(problem).getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/projects/harbor-cafe/overview")
})

it("lets a member look, and says who installs", async () => {
  person.role = "member"
  await open({ app: "ghost" })
  expect(screen.getByText("Ask an owner or admin of your team to install it.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument()
})

it("says so when an app isn't there", async () => {
  await open({ app: "nothing", search: "blog" })
  expect(screen.getByText("This app isn't in the marketplace.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "See all apps" })).toHaveAttribute("href", "/marketplace?search=blog")
})

it("is where + New leads, with the project already chosen", async () => {
  const page = await NewPage({ params: Promise.resolve({ item: "template" }), searchParams: Promise.resolve({ project: "atlas-docs", env: "staging" }) })
  await expect(renderServer(page)).rejects.toEqual(new Redirected("/marketplace?project=atlas-docs&env=staging"))
})

it("is gone while its plugin is off", async () => {
  await backend("/plugins/templates", { method: "PUT", body: { enabled: false } })
  await open()
  expect(screen.queryByLabelText("Search apps")).not.toBeInTheDocument()
})
