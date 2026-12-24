import { cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const refused = vi.hoisted(() => ({ path: "" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: (path: string, init?: object) =>
      refused.path && path.includes(refused.path)
        ? Promise.reject(new ApiError(502, { detail: "Analytics is down" }))
        : real.api(path, init),
  }
})

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  refused.path = ""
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
const fact = (name: string) => screen.getByText(name, { selector: "dt" }).nextElementSibling

it("shows what is live", async () => {
  await open("harbor-cafe")
  expect(within(fact("Address") as HTMLElement).getByRole("link")).toHaveAttribute("href", "https://harbor-cafe.example")
  expect(fact("Version")).toHaveTextContent("Christmas opening hours")
  expect(fact("From")).toHaveTextContent("main branch, commit 30fa97b")
  expect(fact("Deployed")).toHaveTextContent("13 Dec by Sam Reed, in 48 seconds")
  expect(screen.getByRole("link", { name: "See the build log" })).toHaveAttribute(
    "href", expect.stringMatching(/^\/projects\/harbor-cafe\/apps\/web\/deployments\?id=d\d+$/),
  )
})

it.each([
  ["running", "Live"],
  ["stopped", "Stopped"],
  ["unknown", "The server can't say if this is running"],
])("says so when the main app is %s", async (state, heading) => {
  await open("harbor-cafe")
  cleanup()
  const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; services: { state: string }[] }[] } }).__tetraSample
  store.projects.find((p) => p.slug === "harbor-cafe")!.services[0].state = state
  await open("harbor-cafe")
  expect(screen.getByRole("heading", { level: 2, name: heading })).toBeInTheDocument()
  expect(fact("Version")).toHaveTextContent("Christmas opening hours")
})

it("leaves out what isn't known", async () => {
  await open("old-journal")
  expect(screen.getByText("Imported from another server. Deploying from Git isn't available for this app.")).toBeInTheDocument()
  expect(fact("Deployed")).toHaveTextContent(/^4 Dec$/)
  expect(screen.queryByText("From", { selector: "dt" })).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "See the build log" })).not.toBeInTheDocument()
})

it("lists services with their state", async () => {
  await open("harbor-cafe")
  const group = (name: string) => within(screen.getByRole("region", { name })).getAllByRole("listitem").map((l) => l.textContent)
  expect(group("Apps")).toEqual([
    "webNext.js app, 212 MB of memory · harbor-cafe.example (opens in a new tab)Running•••",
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
  expect(mail.getAllByRole("link")[0]).toHaveAttribute("href", expect.stringMatching(/^\/domains\/[^/]+\/mail$/))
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
  expect(services().getByRole("link", { name: "web" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/deployments")
  unmount()
  await backend("/plugins/databases", { method: "PUT", body: { enabled: false } })
  await open("harbor-cafe")
  expect(services().queryByRole("link", { name: /database/ })).not.toBeInTheDocument()
})

it("offers to roll back to a version that is still kept", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: /^Allergy labels on the menu/ }))
  expect(screen.getByText("Live from 9 Dec to 13 Dec.")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Roll back to this version" }))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/deployments\?id=/)))
  expect(api.mock.calls[0][0]).toMatch(/\/console\/projects\/harbor-cafe\/deployments\/d\d+\/rollback/)
})

it("offers to build a version again when its image is gone", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: /^First version/ }))
  expect(screen.getByText(/Its image is no longer kept\./)).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Build this commit again" }))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/deploy", {
    method: "POST", body: { env: "production", app: "web", commit: "1f0c3a9b2" },
  })
})

it("offers nothing for a past version that is the same as the live one", async () => {
  const path = "/console/projects/harbor-cafe"
  const versions = await backend<{ id: string; commit: string }[]>(`${path}/deployments?env=production&app=web`)
  await backend(`${path}/deployments/${versions.find((d) => d.commit.startsWith("e4418c3"))!.id}/rollback`, { method: "POST" })
  vi.setSystemTime(now.getTime() + 2 * 24 * 60 * 60 * 1000)
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: /^Allergy labels on the menu, live from/ }))
  expect(screen.getByText(/The same version is live now\./)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Roll back|Build this/ })).not.toBeInTheDocument()
})

it("explains a failure and leads to its log", async () => {
  await open("field-notes")
  await userEvent.click(screen.getByRole("button", { name: "Import notes from a file, failed on 15 Dec" }))
  expect(screen.getByText("Failed on 15 Dec. It never reached visitors.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "See what went wrong" })).toHaveAttribute(
    "href", expect.stringMatching(/field-notes\/apps\/web\/deployments\?id=d\d+$/),
  )
})

it("leads from joined versions to the list", async () => {
  for (const at of [0, 60, 120]) {
    vi.setSystemTime(now.getTime() + at * 1000)
    await backend("/console/projects/harbor-cafe/deploy", { method: "POST", body: {} })
  }
  vi.setSystemTime(now.getTime() + 24 * 60 * 60 * 1000)
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: /^2 versions/ }))
  expect(screen.getByRole("link", { name: "See these versions" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/deployments")
})

it("leads from joined failures to the list", async () => {
  const path = "/console/projects/field-notes/deployments"
  const all = await backend<{ id: string; status: string }[]>(`${path}?env=production&app=web`)
  const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; deployments: { id: string }[] }[] } }).__tetraSample
  const { deployments } = store.projects.find((p) => p.slug === "field-notes")!
  deployments.push({ ...deployments.find((d) => d.id === all.find((x) => x.status === "error")!.id)!, id: "again" })
  await open("field-notes")
  await userEvent.click(screen.getByRole("button", { name: "2 deployments, failed on 15 Dec" }))
  expect(screen.getByText("They failed close together and never reached visitors.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "See these deployments" })).toHaveAttribute("href", "/projects/field-notes/apps/web/deployments")
})

it("says when a new version is on its way", async () => {
  const { id } = await backend<{ id: string }>("/console/projects/harbor-cafe/deploy", { method: "POST", body: {} })
  const { unmount } = await open("harbor-cafe")
  expect(screen.getByRole("link", { name: "Winter drinks" })).toHaveAttribute("href", `/projects/harbor-cafe/apps/web/deployments?id=${id}`)
  expect(screen.getByText(/^Deploying now:/)).toBeInTheDocument()
  unmount()
  vi.setSystemTime(now.getTime() + 60_000)
  await open("harbor-cafe")
  expect(screen.queryByText(/^Deploying now:/)).not.toBeInTheDocument()
})

it("shows a card for each plugin that is on, in order", async () => {
  await open("harbor-cafe")
  const cards = within(screen.getByRole("region", { name: "From plugins" }))
  expect(cards.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Visitors", "Uptime", "Errors", "Latest log lines"])
  expect(cards.getByText("All 2 up")).toBeInTheDocument()
  expect(cards.getByText("2 seen since the last deployment")).toBeInTheDocument()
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
  expect(screen.getByText("2 seen since the last deployment")).toBeInTheDocument()
})

it("makes a preview live", async () => {
  await open("harbor-cafe", { env: "new-menu" })
  expect(screen.getByText(/Visitors don't see this version\./)).toBeInTheDocument()
  expect(screen.queryByRole("group", { name: "Versions in the last 30 days" })).not.toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "From plugins" })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Make it live" }))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/make-live", { method: "POST", body: { env: "new-menu" } })
  await waitFor(() =>
    expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/^\/projects\/harbor-cafe\/apps\/web\/deployments\?id=/)),
  )
})

it("helps to add the first app", async () => {
  await open("spring-campaign")
  expect(screen.getByText("Add an app to put this project online.")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "+ New" }))
  expect(screen.getByRole("menuitem", { name: /Project from Git/ })).toHaveAttribute("href", "/new/project?project=spring-campaign")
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

  it("data_box_only_for_template_and_imported_apps", async () => {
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
    await menu("web")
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

  it("offers a Git app only Remove: it is started by deploying", async () => {
    await open("harbor-cafe")
    await menu("web")
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Remove"])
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
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Start", "Stop", "Restart", "Remove"])
  })
})
