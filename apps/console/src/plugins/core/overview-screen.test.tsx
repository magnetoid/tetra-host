import { act, cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { now } from "@/test/deployments"
import { offered } from "@/test/menu"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", async () => (await import("@/test/list-view")).listView)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const refused = vi.hoisted(() => ({ path: "", role: "" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      if (refused.path && path.includes(refused.path)) throw new ApiError(502, { detail: "Analytics is down" })
      const body = await real.api<{ person?: object }>(path, init)
      return refused.role && path === "/meta/capabilities" ? { ...body, person: { ...body.person, role: refused.role } } : body
    },
  }
})

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  Object.assign(refused, { path: "", role: "" })
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

const open = async (project: string, search: Record<string, string> = {}) =>
  renderServer(
    await TabPage({ params: Promise.resolve({ project, tab: "overview" }), searchParams: Promise.resolve(search) }),
  )

it("lists services with their state", async () => {
  await open("harbor-cafe")
  const group = (name: string) => within(screen.getByRole("region", { name })).getAllByRole("listitem").map((l) => l.textContent)
  expect(group("Apps")).toEqual([
    "webNext.js app, 212 MB of memory · harbor-cafe.example (opens in a new tab)Live since 13 Dec•••",
  ])
  expect(group("Databases")).toEqual(["databasePostgres 17, 640 MB, backed up at 03:00Running•••"])
})

const groups = () =>
  within(screen.getByRole("region", { name: "Services" })).getAllByRole("heading", { level: 3 }).map((h) => h.textContent)

it("lists mail, DNS and storage beside apps and databases, each leading to its own page", async () => {
  await backend("/plugins/storage", { method: "PUT", body: { enabled: true } })
  await open("harbor-cafe")
  expect(groups()).toEqual(["Apps", "Databases", "Mail", "DNS", "File storage"])
  // A group is replaced once its services are read, so it is looked up again each time.
  const row = (group: string) => waitFor(() => within(within(screen.getByRole("region", { name: group })).getByRole("list")))
  const mail = await row("Mail")
  expect(mail.getAllByRole("link")[0]).toHaveAttribute("href", expect.stringMatching(/^\/projects\/[^/]+\/mail\?mail=[^&]+$/))
  expect(mail.getAllByRole("listitem")[0]).toHaveTextContent(/\d+ mailbox(es)?, \d+ forwards?On$/)
  const dns = await row("DNS")
  expect(dns.getAllByRole("link")[0]).toHaveAttribute("href", expect.stringMatching(/^\/projects\/harbor-cafe\/dns\?domain=/))
  expect(dns.getAllByRole("listitem")[0]).toHaveTextContent("Records kept in Cloudflare")
  expect((await row("File storage")).getByRole("link", { name: "Menu photos" })).toBeInTheDocument()
})

it("leaves out storage while its plugin is off", async () => {
  await open("harbor-cafe")
  expect(groups()).toEqual(["Apps", "Databases", "Mail", "DNS"])
})

it("still lists the other services when mail doesn't answer", async () => {
  refused.path = "/harbor-cafe/mail"
  vi.spyOn(console, "error").mockImplementation(() => {})
  await open("harbor-cafe")
  expect(await screen.findByText("Mail can't be read right now.")).toBeInTheDocument()
  expect(await screen.findByText("Records kept in Cloudflare")).toBeInTheDocument()
})

it("shows only apps and databases outside production", async () => {
  await open("harbor-cafe", { env: "new-menu" })
  expect(groups()).not.toContain("Mail")
})

it("leads to a database's page only while Databases is on", async () => {
  const { unmount } = await open("harbor-cafe")
  const services = () => within(screen.getByRole("region", { name: "Services" }))
  expect(services().getByRole("link", { name: /database/ })).toHaveAttribute("href", "/projects/harbor-cafe/databases/db-harbor")
  expect(services().getByRole("link", { name: "web" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/overview")
  unmount()
  await backend("/plugins/databases", { method: "PUT", body: { enabled: false } })
  await open("harbor-cafe")
  expect(services().queryByRole("link", { name: /database/ })).not.toBeInTheDocument()
})

it("shows a card for each plugin that is on, in order", async () => {
  await open("harbor-cafe")
  const cards = within(screen.getByRole("region", { name: "From plugins" }))
  expect(cards.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Visitors", "Uptime", "Latest log lines"])
  expect(cards.getByText("All 2 up")).toBeInTheDocument()
})

it("shows the newest log lines, and leads to the errors", async () => {
  await open("harbor-cafe")
  expect(within(screen.getByRole("list", { name: "Newest lines" })).getAllByRole("listitem")).toHaveLength(5)
  expect(screen.getByRole("link", { name: /^\d+ errors$/ })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/logs?level=error")
  expect(screen.getByRole("link", { name: "See all logs" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/logs")
})

it("still shows the other cards when one fails", async () => {
  refused.path = "/cards/visitors"
  vi.spyOn(console, "error").mockImplementation(() => {})
  await open("harbor-cafe")
  expect(screen.getByText("Visitors couldn't be loaded.")).toBeInTheDocument()
  expect(screen.getByText("All 2 up")).toBeInTheDocument()
})

it("shows services, not one app's versions", async () => {
  await open("atlas-docs")
  expect(within(screen.getByRole("region", { name: "Apps" })).getAllByRole("link", { name: /^(web|api)$/ }).map((l) => l.getAttribute("href")))
    .toEqual(["/projects/atlas-docs/apps/web/overview", "/projects/atlas-docs/apps/api/overview"])
  expect(screen.queryByText("Last 30 days")).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "See the build log" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /^Deploy/ })).not.toBeInTheDocument()
})

it("says in its row what an app is up to", async () => {
  const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; services: { name: string; state: string; everRan: boolean; origin: string }[] }[] } }).__tetraSample
  const web = store.projects.find((p) => p.slug === "atlas-docs")!.services.find((s) => s.name === "web")!
  const row = async () => {
    cleanup()
    await open("atlas-docs")
    return within(screen.getByRole("region", { name: "Apps" })).getAllByRole("listitem")[0]
  }
  await backend("/console/projects/atlas-docs/deploy", { method: "POST", body: { app: "web" } })
  expect(await row()).toHaveTextContent("Deploying now")
  vi.setSystemTime(now.getTime() + 60_000)
  expect(await row()).toHaveTextContent("Live since 15 Dec")
  web.state = "stopped"
  expect(await row()).toHaveTextContent("Stopped")
  web.state = "unknown"
  expect(await row()).toHaveTextContent("Can't be checked now")
  Object.assign(web, { state: "running", origin: "template" })
  expect(await row()).toHaveTextContent("Running")
  Object.assign(web, { origin: "git", everRan: false })
  web.state = "stopped"
  expect(await row()).toHaveTextContent("Nothing is live yet")
})

it("says what failed and what still runs, and leads to that deployment", async () => {
  await open("field-notes")
  const [failed] = await backend<{ id: string }[]>("/console/projects/field-notes/deployments?env=production&app=web")
  const web = within(within(screen.getByRole("region", { name: "Apps" })).getAllByRole("listitem")[0])
  expect(web.getByText("The version from 7 Dec still runs")).toBeInTheDocument()
  expect(web.getByRole("link", { name: "Build failed 15 Dec, 02:24" })).toHaveAttribute("href", `/projects/field-notes/apps/web/deployments?id=${failed.id}`)
})

it("says under the project's name how it is, on every tab", async () => {
  await open("harbor-cafe")
  const header = () => document.querySelector("header")!
  expect(header()).toHaveTextContent("Live. “Christmas opening hours”, since 13 Dec by Sam Reed.")
  cleanup()
  await renderServer(await TabPage({ params: Promise.resolve({ project: "field-notes", tab: "activity" }), searchParams: Promise.resolve({}) }))
  expect(header()).toHaveTextContent("Live. “Photos in notes”, since 7 Dec by Sam Reed. web: build failed")
})

describe("+ New service", () => {
  const header = () => within(document.querySelector("header")!)

  it("offers what a project can hold, and says where it goes", async () => {
    await open("atlas-docs", { env: "staging" })
    await userEvent.click(header().getByRole("button", { name: "+ New service" }))
    expect(screen.getAllByRole("menuitem").map((i) => [i.firstChild!.textContent, i.getAttribute("href")])).toEqual([
      ["App from Git", "/new/project?project=atlas-docs&env=staging"],
      ["Database", "/new/database?project=atlas-docs&env=staging"],
      ["App from the marketplace", "/new/template?project=atlas-docs&env=staging"],
    ])
  })

  it("helps to add the first app", async () => {
    await open("spring-campaign")
    expect(screen.getByText("Add an app to put this project online.")).toBeInTheDocument()
    await userEvent.click(screen.getAllByRole("button", { name: "+ New service" })[1])
    expect(screen.getByRole("menuitem", { name: /App from Git/ })).toHaveAttribute("href", "/new/project?project=spring-campaign")
  })

  it("isn't offered to members or in a preview", async () => {
    await open("harbor-cafe", { env: "new-menu" })
    expect(screen.queryByRole("button", { name: "+ New service" })).not.toBeInTheDocument()
    cleanup()
    refused.role = "member"
    await open("spring-campaign")
    expect(screen.queryByRole("button", { name: "+ New service" })).not.toBeInTheDocument()
    expect(screen.getByText("No app here yet")).toBeInTheDocument()
  })
})

describe("a service's menu", () => {
  const services = () => within(screen.getByRole("region", { name: "Services" }))
  const menu = async (name: string) => userEvent.click(services().getByRole("button", { name: `Actions for ${name}` }))

  it("remove_asks_for_the_name", async () => {
    await open("harbor-cafe")
    await menu("database")
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove" }))
    const dialog = within(screen.getByRole("alertdialog"))
    expect(dialog.getByText(/its data and all of its backups/)).toBeInTheDocument()
    const remove = dialog.getByRole("button", { name: "Remove" })
    expect(remove).toBeDisabled()
    await userEvent.type(dialog.getByLabelText("Type database to confirm"), "database")
    await userEvent.click(remove)
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/services/db-harbor?confirm=database&env=production", {
        method: "DELETE",
      }),
    )
    expect(router.refresh).toHaveBeenCalled()
  })

  it("data_box_for_apps_and_never_for_databases", async () => {
    const { unmount } = await open("old-journal")
    await menu("web")
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove" }))
    const box = within(screen.getByRole("alertdialog")).getByRole("checkbox", { name: "Also delete its data" })
    expect(box).not.toBeChecked()
    await userEvent.click(box)
    await userEvent.type(within(screen.getByRole("alertdialog")).getByLabelText("Type web to confirm"), "web")
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }))
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/console/projects/old-journal/services/web?confirm=web&env=production&data=true", {
        method: "DELETE",
      }),
    )
    unmount()
    await open("harbor-cafe")
    await menu("database")
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove" }))
    expect(within(screen.getByRole("alertdialog")).queryByRole("checkbox")).not.toBeInTheDocument()
  })

  it("restarts a database and an imported app where each one is restarted", async () => {
    const { unmount } = await open("harbor-cafe")
    await menu("database")
    await userEvent.click(screen.getByRole("menuitem", { name: "Restart" }))
    expect(api).toHaveBeenCalledWith("/databases/db-harbor/restart", { method: "POST" })
    unmount()
    await open("old-journal")
    await menu("web")
    await userEvent.click(screen.getByRole("menuitem", { name: "Restart" }))
    expect(api).toHaveBeenCalledWith("/apps/web/restart", { method: "POST" })
  })

  it("deploys a Git app", async () => {
    await open("harbor-cafe")
    await menu("web")
    expect(offered()).toEqual(["Deploy", "Restart", "Stop", "Remove"])
    await userEvent.click(screen.getByRole("menuitem", { name: "Deploy" }))
    expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/deploy", { method: "POST", body: { env: "production", app: "web" } })
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/apps\/web\/deployments\?id=/)))
  })

  it("leaves a database out while Databases is off, as the backend does", async () => {
    await backend("/plugins/databases", { method: "PUT", body: { enabled: false } })
    await open("harbor-cafe")
    expect(services().queryByText("database")).not.toBeInTheDocument()
    expect(services().getByRole("button", { name: "Actions for web" })).toBeInTheDocument()
  })

  it("keeps a template app's menu while Templates is off: starting and removing an app is the core's", async () => {
    await backend("/plugins/templates", { method: "PUT", body: { enabled: false } })
    await open("old-journal")
    await menu("web")
    expect(offered()).toEqual(["Restart", "Stop", "Remove"])
  })

  it("only deploys for a member and in a preview", async () => {
    refused.role = "member"
    await open("harbor-cafe")
    await menu("web")
    expect(offered()).toEqual(["Deploy"])
    await userEvent.keyboard("{Escape}")
    expect(services().queryByRole("button", { name: "Actions for database" })).not.toBeInTheDocument()
    cleanup()
    refused.role = ""
    await open("harbor-cafe", { env: "new-menu" })
    await menu("web")
    expect(offered()).toEqual(["Deploy"])
  })

  it("starts what was stopped, after which it has Stop again", async () => {
    await open("harbor-cafe")
    await menu("web")
    await userEvent.click(screen.getByRole("menuitem", { name: "Stop" }))
    await userEvent.click(within(screen.getByRole("alertdialog", { name: "Stop web?" })).getByRole("button", { name: "Stop" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    cleanup()
    await open("harbor-cafe")
    expect(services().getByText("Stopped")).toBeInTheDocument()
    await menu("web")
    expect(offered()).toEqual(["Deploy", "Start", "Remove"])
    await userEvent.click(screen.getByRole("menuitem", { name: "Start" }))
    cleanup()
    await open("harbor-cafe")
    await menu("web")
    expect(offered()).toEqual(["Deploy", "Restart", "Stop", "Remove"])
  })
})

it("stays current", async () => {
  vi.useRealTimers() // Only the date is made up in this file.
  vi.useFakeTimers({ now })
  await open("harbor-cafe")
  await act(() => vi.advanceTimersByTimeAsync(29_000))
  expect(router.refresh).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(1000))
  expect(router.refresh).toHaveBeenCalledTimes(1)
})

it("leads from what a card says to where it is settled", async () => {
  await open("harbor-cafe")
  expect(screen.getByRole("link", { name: "See analytics" })).toHaveAttribute("href", "/projects/harbor-cafe/analytics")
  cleanup()
  for (const check of await backend<{ checks: { id: string }[] }>("/console/projects/harbor-cafe/uptime").then((u) => u.checks)) {
    await backend(`/console/projects/harbor-cafe/uptime/${check.id}`, { method: "DELETE" })
  }
  await open("harbor-cafe")
  expect(within(screen.getByText(/^No checks yet/)).getByRole("link", { name: "project's settings" }))
    .toHaveAttribute("href", "/projects/harbor-cafe/settings/alerts")
})
