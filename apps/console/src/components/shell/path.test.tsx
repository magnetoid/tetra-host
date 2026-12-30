import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import PathSlot from "@/app/(console)/@path/[...path]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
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
afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

const at = async (address: string) => {
  const url = new URL(address, "https://console.example")
  return renderServer(await PathSlot({
    params: Promise.resolve({ path: url.pathname.slice(1).split("/") }), searchParams: Promise.resolve(Object.fromEntries(url.searchParams)),
  }))
}
const nav = () => within(screen.getByRole("navigation", { name: "Breadcrumbs" }))
/** Each step with where it leads, or null for the page that is open. */
const steps = () => nav().getAllByRole("listitem").map((li) => {
  const link = within(li).queryByRole("link")
  return [(link ?? li.querySelector("[aria-current=page]"))?.textContent, link?.getAttribute("href") ?? null]
})
const items = () => screen.getAllByRole("menuitem").map((l) => [l.textContent, l.getAttribute("href")])
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }))

describe("the steps", () => {
  it.each([
    ["/projects", [["Projects", null]]],
    ["/projects/atlas-docs/overview", [["Projects", "/projects"], ["Atlas Docs", "/projects/atlas-docs/overview"], ["Overview", null]]],
    ["/projects/atlas-docs/settings/backups?env=staging", [
      ["Projects", "/projects"], ["Atlas Docs", "/projects/atlas-docs/overview?env=staging"],
      ["Settings", "/projects/atlas-docs/settings?env=staging"], ["Backups", null],
    ]],
    ["/projects/atlas-docs/apps/api/logs", [
      ["Projects", "/projects"], ["Atlas Docs", "/projects/atlas-docs/overview"],
      ["api", "/projects/atlas-docs/apps/api/overview"], ["Logs", null],
    ]],
    ["/projects/nowhere/overview", [["Projects", "/projects"]]],
    ["/domains/harborcafe.example/dns", [
      ["Domains", "/domains"], ["harborcafe.example", "/domains/harborcafe.example"], ["DNS", null],
    ]],
    ["/settings/members", [["Settings", "/settings"], ["Members", null]]],
    ["/admin/accounts/harbor", [["Platform admin", "/admin"], ["Accounts", "/admin/accounts"], ["harbor", null]]],
  ])("of %s", async (address, expected) => {
    await at(address)
    expect(steps()).toEqual(expected)
  })

  it("name a database, not its number", async () => {
    const { services } = await backend<{ services: { kind: string; name: string; ref: string }[] }>("/console/projects/atlas-docs")
    const db = services.find((s) => s.kind === "database")!
    await at(`/projects/atlas-docs/databases/${db.ref}`)
    expect(steps().at(-1)).toEqual([db.name, null])
  })

  it("are none on a page that leads on", async () => {
    await at("/go/app/web")
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument()
  })

  it("don't take the page along when the project can't be read", async () => {
    vi.stubEnv("TETRA_SAMPLE_DATA", "")
    const capabilities = await (async () => { vi.stubEnv("TETRA_SAMPLE_DATA", "1"); return backend("/meta/capabilities") })()
    vi.stubEnv("TETRA_SAMPLE_DATA", "")
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      String(url).endsWith("/meta/capabilities") ? Response.json(capabilities) : Response.json({ detail: "Broken." }, { status: 500 })))
    await at("/projects/atlas-docs/overview")
    expect(steps()).toEqual([["Projects", "/projects"]])
  })
})

describe("the menu of other projects", () => {
  it("is read when it is opened, and keeps the tab", async () => {
    await at("/projects/harbor-cafe/analytics")
    expect(api).not.toHaveBeenCalled()
    await press("Other projects")
    expect(api).toHaveBeenCalledExactlyOnceWith("/console/projects")
    await screen.findByRole("menuitem", { name: "Atlas Docs" })
    expect(items()).toContainEqual(["Atlas Docs", "/projects/atlas-docs/analytics"])
    expect(items().map(([name]) => name)).not.toContain("Harbor Cafe")
    expect(items().at(-1)).toEqual(["All projects", "/projects"])
  })

  it("leads from an app to the other project's Overview, as it may have no such app", async () => {
    await at("/projects/harbor-cafe/apps/web/logs")
    await press("Other projects")
    await screen.findByRole("menuitem", { name: "Atlas Docs" })
    expect(items()).toContainEqual(["Atlas Docs", "/projects/atlas-docs/overview"])
  })

  it("says so when they can't be read", async () => {
    api.mockRejectedValue(new Error("offline"))
    await at("/projects/harbor-cafe/overview")
    await press("Other projects")
    expect(await screen.findByRole("menuitem", { name: "The projects couldn't be loaded." })).toHaveAttribute("aria-disabled", "true")
    expect(items().slice(1)).toEqual([["All projects", "/projects"]])
  })

  it("says so when there are none", async () => {
    api.mockResolvedValue([{ slug: "harbor-cafe", name: "Harbor Cafe" }])
    await at("/projects/harbor-cafe/overview")
    await press("Other projects")
    expect(await screen.findByText("No other projects yet.")).toBeInTheDocument()
  })
})

describe("the menu of other services", () => {
  it("leads to the project's others", async () => {
    await at("/projects/atlas-docs/apps/api/variables")
    await press("Other services")
    expect(items()).toContainEqual(["web", "/projects/atlas-docs/apps/web/overview"])
    expect(items()).toContainEqual(["cache", expect.stringMatching(/^\/projects\/atlas-docs\/databases\//)])
    expect(items().map(([name]) => name)).not.toContain("api")
  })

  it("isn't there for the only service", async () => {
    await at("/projects/field-notes/apps/web/overview")
    expect(screen.queryByRole("button", { name: "Other services" })).not.toBeInTheDocument()
  })
})

it("leads to other domains, at the tab that is open", async () => {
  const { domains } = await backend<{ domains: { name: string }[] }>("/domains/overview")
  await at(`/domains/${domains[0].name}/dns`)
  await press("Other domains")
  await screen.findByRole("menuitem", { name: domains[1].name })
  expect(items()).toContainEqual([domains[1].name, `/domains/${domains[1].name}/dns`])
  expect(items().map(([name]) => name)).not.toContain(domains[0].name)
})
