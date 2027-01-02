import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import ConsoleLayout from "@/app/(console)/layout"
import MenuPage from "@/app/(console)/[menu]/page"
import NewPage from "@/app/(console)/new/[item]/page"
import SectionPage from "@/app/(console)/settings/[section]/page"
import RootError from "@/app/error"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities } from "@/contract/plugins"
import { api, resetSampleStore } from "@/lib/api-server"
import { place } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { MainMenu } from "./main-menu"
import { NewMenu } from "./new-menu"
import { NotAvailable, SwitchedOff } from "./not-available"
import { Rail } from "./rail"

const leaveFor = vi.hoisted(() => vi.fn())
vi.mock("@/lib/leave-for", () => ({ leaveFor }))
vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }), headers: async () => new Headers() }))

let capabilities: Capabilities
beforeEach(async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
  leaveFor.mockClear()
  place.pathname = "/projects"
  capabilities = await api<Capabilities>("/meta/capabilities")
})
afterEach(() => vi.unstubAllEnvs())

describe("main menu", () => {
  it("links the eight parts in order", () => {
    render(<MainMenu items={capabilities.items.menu} pathname="/projects" />)
    const links = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link")
    expect(links.map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Projects", "/projects"], ["Marketplace", "/marketplace"], ["Domains", "/domains"], ["Analytics", "/analytics"], ["Security", "/security"], ["Activity", "/activity"],
      ["Usage", "/usage"], ["Settings", "/settings"],
    ])
  })

  it("marks Projects while inside a project", () => {
    render(<MainMenu items={capabilities.items.menu} pathname="/projects/harbor-cafe/activity" />)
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

  it("shows the menu of Platform admin instead of the main one, with a way back", () => {
    place.pathname = "/admin/accounts/harbor-cafe"
    render(<Rail capabilities={capabilities} />)
    expect(screen.queryByRole("navigation", { name: "Main" })).not.toBeInTheDocument()
    const menu = within(screen.getByRole("navigation", { name: "Platform admin" }))
    expect(menu.getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Overview", "/admin/overview"], ["Accounts", "/admin/accounts"], ["Admins", "/admin/admins"], ["Plans", "/admin/plans"],
      ["AI credits", "/admin/ai-credits"], ["Backups", "/admin/backups"], ["Security", "/admin/security"], ["Email", "/admin/email"], ["Audit log", "/admin/audit-log"], ["Plugins", "/admin/plugins"],
    ])
    expect(menu.getByRole("link", { current: "page" })).toHaveTextContent("Accounts")
    expect(screen.getByRole("link", { name: "Back to Projects" })).toHaveAttribute("href", "/projects")
    expect(screen.queryByRole("link", { name: "Platform admin" })).not.toBeInTheDocument()
  })

  it("keeps the main menu for others who open an address of Platform admin", () => {
    place.pathname = "/admin/accounts"
    render(<Rail capabilities={{ ...capabilities, person: { ...capabilities.person, role: "owner" } }} />)
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument()
    expect(screen.queryByRole("navigation", { name: "Platform admin" })).not.toBeInTheDocument()
  })

  it("switches between light and dark from the account menu", async () => {
    document.documentElement.dataset.theme = "light"
    render(<Rail capabilities={capabilities} />)
    await userEvent.click(screen.getByRole("button", { name: /Sam Reed/ }))
    await userEvent.click(screen.getByRole("menuitem", { name: "Use dark colours" }))
    expect(document.documentElement.dataset.theme).toBe("dark")
  })
})

describe("signing out", () => {
  const signOut = async () => {
    render(<Rail capabilities={capabilities} />)
    await userEvent.click(screen.getByRole("button", { name: /Sam Reed/ }))
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }))
  }

  it("ends the session and leads to the sign-in", async () => {
    const fetch = vi.fn(async () => new Response(null, { status: 204 }))
    vi.stubGlobal("fetch", fetch)
    await signOut()
    expect(fetch).toHaveBeenCalledWith("/api/session", { method: "DELETE" })
    await vi.waitFor(() => expect(leaveFor).toHaveBeenCalledWith("/auth/login"))
  })

  it("stays and says so when it didn't work", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")))
    render(<Toaster />)
    await signOut()
    expect(await screen.findByText("You're still signed in. The server didn't answer.")).toBeInTheDocument()
    expect(leaveFor).not.toHaveBeenCalled()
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
    await userEvent.click(screen.getByRole("button", { name: "+ New service" }))
    // Only what a project can hold. A domain and a mailbox aren't services.
    expect(screen.getAllByRole("menuitem").map((i) => i.firstChild!.textContent)).toEqual(["App from Git", "Database", "App from the marketplace"])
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

  it("sends platform admins to Plugins and tells others nothing about them", () => {
    const { rerender } = render(<SwitchedOff role="platform_admin" />)
    expect(screen.getByText(gone)).toBeInTheDocument()
    expect(screen.getByRole("link")).toHaveAttribute("href", "/settings/plugins")
    for (const role of ["owner", "admin", "member"] as const) {
      rerender(<SwitchedOff role={role} />)
      expect(screen.getByRole("link")).toHaveAttribute("href", "/projects")
      expect(screen.queryByText(/plugin/i)).not.toBeInTheDocument()
    }
  })

  it("shows a menu page only while its plugin is on", async () => {
    const { unmount } = await renderServer(await MenuPage(props("menu", "analytics")))
    expect(screen.getByRole("heading", { level: 1, name: "Analytics" })).toBeInTheDocument()
    unmount()
    await switchOff("analytics")
    await renderServer(await MenuPage(props("menu", "analytics")))
    expect(screen.getByText(gone)).toBeInTheDocument()
  })

  it("shows a settings section and a new item only while their plugin is on", async () => {
    await switchOff("addons")
    await switchOff("databases")
    await renderServer(await SectionPage(props("section", "add-ons")))
    await renderServer(await NewPage(props("item", "database")))
    expect(screen.getAllByText(gone)).toHaveLength(2)
  })

  it("leaves a failed connection to the error page, which can try again", async () => {
    vi.stubEnv("TETRA_SAMPLE_DATA", "")
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
    await expect(ConsoleLayout({ children: <p>the page</p> })).rejects.toThrow("The server didn't answer. Try again.")

    vi.spyOn(console, "error").mockImplementation(() => {})
    const retry = vi.fn()
    render(<RootError error={new Error("x")} unstable_retry={retry} />)
    expect(screen.getByRole("heading", { level: 1, name: "This page couldn't be loaded" })).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Try again" }))
    expect(retry).toHaveBeenCalled()
  })
})
