import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import ConsoleLayout from "@/app/(console)/layout"
import MenuPage from "@/app/(console)/[menu]/page"
import NewPage from "@/app/(console)/new/[item]/page"
import SectionPage from "@/app/(console)/settings/[section]/page"
import type { Capabilities } from "@/contract/plugins"
import { api, resetSampleStore } from "@/lib/api-server"
import { place } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { MainMenu } from "./main-menu"
import { NewMenu } from "./new-menu"
import { NotAvailable, SwitchedOff } from "./not-available"
import { Rail } from "./rail"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let capabilities: Capabilities
beforeEach(async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
  place.pathname = "/projects"
  capabilities = await api<Capabilities>("/meta/capabilities")
})
afterEach(() => vi.unstubAllEnvs())

describe("main menu", () => {
  it("links the five parts in order", () => {
    render(<MainMenu items={capabilities.items.menu} pathname="/projects" />)
    const links = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link")
    expect(links.map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Projects", "/projects"], ["Domains", "/domains"], ["Activity", "/activity"],
      ["Usage", "/usage"], ["Settings", "/settings"],
    ])
  })

  it("marks Projects while inside a project", () => {
    render(<MainMenu items={capabilities.items.menu} pathname="/projects/harbor-cafe/logs" />)
    expect(screen.getAllByRole("link", { current: "page" }).map((l) => l.textContent)).toEqual(["Projects"])
  })
})

describe("bottom of the menu", () => {
  it("shows Platform admin to platform admins only", () => {
    const { rerender } = render(<Rail capabilities={capabilities} />)
    expect(screen.getByRole("link", { name: "Platform admin" })).toHaveAttribute("href", "/admin")
    rerender(<Rail capabilities={{ ...capabilities, person: { ...capabilities.person, role: "owner" } }} />)
    expect(screen.queryByRole("link", { name: "Platform admin" })).not.toBeInTheDocument()
  })

  it("switches between light and dark from the account menu", async () => {
    document.documentElement.dataset.theme = "light"
    render(<Rail capabilities={capabilities} />)
    await userEvent.click(screen.getByRole("button", { name: /Sam Reed/ }))
    await userEvent.click(screen.getByRole("menuitem", { name: "Use dark colours" }))
    expect(document.documentElement.dataset.theme).toBe("dark")
  })
})

describe("+ New", () => {
  it("opens by keyboard and links each item", async () => {
    render(<NewMenu items={capabilities.items.new_items} />)
    await userEvent.tab()
    await userEvent.keyboard("{Enter}")
    const item = screen.getByRole("menuitem", { name: /Project from Git/ })
    expect(item).toHaveTextContent("Connect a repository and deploy it")
    expect(item).toHaveAttribute("href", "/new/project")
  })

  it("passes on the project and environment", async () => {
    render(<NewMenu items={capabilities.items.new_items} project="harbor-cafe" env="staging" />)
    await userEvent.click(screen.getByRole("button", { name: "+ New" }))
    expect(screen.getByRole("menuitem", { name: /Database/ })).toHaveAttribute(
      "href", "/new/database?project=harbor-cafe&env=staging",
    )
  })
})

describe("missing screens", () => {
  const gone = "This page isn't available. Its plugin may be switched off."
  const props = <K extends string>(key: K, value: string) =>
    ({ params: Promise.resolve({ [key]: value } as Record<K, string>), searchParams: Promise.resolve({}) })
  const switchOff = (key: string, more: object = {}) =>
    api(`/plugins/${key}`, { method: "PUT", body: { enabled: false, ...more } })

  it("says so and links back", () => {
    render(<NotAvailable what="Project not found." back={{ href: "/projects", label: "Go to Projects" }} />)
    expect(screen.getByText("Project not found.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Go to Projects" })).toHaveAttribute("href", "/projects")
  })

  it("sends people who can change plugins to Plugins and others to Projects", () => {
    const { rerender } = render(<SwitchedOff role="admin" />)
    expect(screen.getByText(gone)).toBeInTheDocument()
    expect(screen.getByRole("link")).toHaveAttribute("href", "/settings/plugins")
    rerender(<SwitchedOff role="member" />)
    expect(screen.getByRole("link")).toHaveAttribute("href", "/projects")
  })

  it("shows a menu page only while its plugin is on", async () => {
    const { unmount } = await renderServer(await MenuPage(props("menu", "domains")))
    expect(screen.getByRole("heading", { level: 1, name: "Domains" })).toBeInTheDocument()
    unmount()
    await switchOff("domains", { with: ["mail"] })
    await renderServer(await MenuPage(props("menu", "domains")))
    expect(screen.getByText(gone)).toBeInTheDocument()
  })

  it("shows a settings section and a new item only while their plugin is on", async () => {
    await switchOff("addons")
    await switchOff("databases")
    await renderServer(await SectionPage(props("section", "add-ons")))
    await renderServer(await NewPage(props("item", "database")))
    expect(screen.getAllByText(gone)).toHaveLength(2)
  })

  it("explains what to do when nothing is connected", async () => {
    vi.stubEnv("TETRA_SAMPLE_DATA", "")
    await renderServer(await ConsoleLayout({ children: <p>the page</p> }))
    expect(
      screen.getByText("This console isn't connected to a server yet. Start it with TETRA_SAMPLE_DATA=1 to look around."),
    ).toBeInTheDocument()
    expect(screen.queryByText("the page")).not.toBeInTheDocument()
  })
})
