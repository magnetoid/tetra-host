import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { appTab } from "@/test/app-pages"
import { now, ready } from "@/test/deployments"
import { offered } from "@/test/menu"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"
import { app, project } from "@/test/services"

import { LiveVersion } from "./live-version"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const refused = vi.hoisted(() => ({ path: "", role: "", parts: "" }))
const told = vi.hoisted(() => ({ busy: "" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      if (refused.path && path.includes(refused.path)) throw new ApiError(502, { detail: "Analytics is down" })
      const body = await real.api<{ person?: object; services?: object[] }>(path, init)
      if (told.busy && body.services) return { ...body, services: body.services.map((s) => ({ ...s, busy: told.busy })) }
      if (refused.parts && path.includes("/apps/")) return { ...body, parts: [], partsNote: refused.parts }
      return refused.role && path === "/meta/capabilities" ? { ...body, person: { ...body.person, role: refused.role } } : body
    },
  }
})

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  Object.assign(refused, { path: "", role: "", parts: "" })
  told.busy = ""
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

const open = async (project: string, search: Record<string, string> = {}) => renderServer(await appTab(project, "overview", search))
const fact = (name: string) => screen.getByText(name, { selector: "dt" }).nextElementSibling
type Stored = { slug: string; services: { name: string; env: string; state: string; everRan: boolean }[]; deployments: { id: string; outcome: string }[] }
const stored = (slug: string) =>
  (globalThis as unknown as { __tetraSample: { projects: Stored[] } }).__tetraSample.projects.find((p) => p.slug === slug)!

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
  ["unknown", "Can't be checked now"],
])("says so when the app is %s", async (state, heading) => {
  await open("harbor-cafe")
  cleanup()
  stored("harbor-cafe").services[0].state = state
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

it("says in the header what failed, while the card tells about the version that runs", async () => {
  await open("field-notes")
  const header = within(document.querySelector("header")!)
  expect(document.querySelector("header")).toHaveTextContent("Build failed 15 Dec, 02:24. The version from 7 Dec still runs")
  expect(header.getByRole("link", { name: "Build failed 15 Dec, 02:24" })).toHaveAttribute("href", expect.stringMatching(/apps\/web\/deployments\?id=d\d+$/))
  expect(screen.getByRole("heading", { level: 2, name: "Live" })).toBeInTheDocument()
})

it("says that it keeps crashing, and leads to its log", async () => {
  await open("harbor-cafe")
  cleanup()
  Object.assign(stored("harbor-cafe").services[0], { state: "stopped", wrong: "Keeps crashing" })
  await open("harbor-cafe")
  expect(screen.getByRole("heading", { level: 2, name: "Keeps crashing" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Keeps crashing" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/logs")
})

it("says so also while the version that should end it is on its way", () => {
  const crashing = app({ busy: "deploying", state: "stopped", crashing: true })
  render(<LiveVersion project="shop" environment={project([]).environment} service={crashing} live={ready("abc", 2)} />)
  const heading = screen.getByRole("heading", { level: 2, name: "Keeps crashing" })
  expect(heading.querySelector("[aria-hidden]")).toHaveClass("bg-status-err")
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
  const { deployments } = stored("field-notes")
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

it("doesn't offer to make another app of a preview live: that is always the main one", async () => {
  stored("harbor-cafe").services.push({ ...stored("harbor-cafe").services.find((s) => s.env === "new-menu")!, name: "worker" })
  await open("harbor-cafe", { env: "new-menu", app: "worker" })
  expect(screen.getByText(/Visitors don't see this version\./)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Make it live" })).not.toBeInTheDocument()
})

it("leads to the log when the first deployment failed", async () => {
  const notes = stored("field-notes")
  notes.deployments = notes.deployments.filter((d) => d.outcome !== "ready")
  Object.assign(notes.services[0], { everRan: false, state: "stopped" })
  await open("field-notes")
  expect(document.querySelector("header")).toHaveTextContent("Build failed 15 Dec, 02:24. Nothing is live yet")
  expect(screen.getByRole("heading", { name: "Nothing is live yet" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "See the last deployment" }))
    .toHaveAttribute("href", `/projects/field-notes/apps/web/deployments?id=${notes.deployments[0].id}`)
  expect(screen.queryByRole("region", { name: "Parts" })).not.toBeInTheDocument()
})

describe("the parts", () => {
  const parts = () => within(screen.getByRole("region", { name: "Parts" })).getAllByRole("listitem").map((l) => l.textContent)

  it("are listed with how each is", async () => {
    await open("old-journal")
    expect(parts()).toEqual([
      "appweb:2Running", "dbpostgres:17Running", "migrateregistry.example/web:1Finished",
    ])
  })

  it("aren't, when there is only one", async () => {
    await open("harbor-cafe")
    expect(screen.queryByRole("region", { name: "Parts" })).not.toBeInTheDocument()
  })

  it("can be unknown for a while", async () => {
    refused.parts = "The server couldn't be asked for the parts just now."
    await open("old-journal")
    expect(within(screen.getByRole("region", { name: "Parts" })).getByText(refused.parts)).toBeInTheDocument()
    expect(fact("Deployed")).toHaveTextContent("4 Dec")
  })
})

it("shows this app's own errors", async () => {
  await open("harbor-cafe")
  expect(await screen.findByText("2 seen since the last deployment")).toBeInTheDocument()
  cleanup()
  await open("atlas-docs", { app: "api" })
  expect(await screen.findByText("None since the last deployment")).toBeInTheDocument()
})

describe("what can be done with it", () => {
  const actions = () => screen.queryByRole("button", { name: "Actions for web" })
  const inMenu = async () => {
    await userEvent.click(actions()!)
    return offered()
  }

  it("is in the header: a button, and the rest beside it", async () => {
    await open("harbor-cafe")
    expect(screen.getByRole("button", { name: "Deploy" })).toBeInTheDocument()
    expect(await inMenu()).toEqual(["Restart", "Stop"])
    cleanup()
    await open("old-journal")
    expect(await inMenu()).toEqual(["Stop"])
    await userEvent.keyboard("{Escape}")
    await userEvent.click(screen.getByRole("button", { name: "Restart" }))
    expect(api).toHaveBeenCalledWith("/apps/web/restart", { method: "POST" })
  })

  it("is only Deploy for members and in a preview", async () => {
    await open("harbor-cafe", { env: "new-menu" })
    expect(screen.getByRole("button", { name: "Deploy" })).toBeInTheDocument()
    expect(actions()).not.toBeInTheDocument()
    cleanup()
    refused.role = "member"
    await open("harbor-cafe")
    expect(screen.getByRole("button", { name: "Deploy" })).toBeInTheDocument()
    expect(actions()).not.toBeInTheDocument()
    cleanup()
    await open("old-journal")
    expect(screen.queryByRole("button", { name: "Restart" })).not.toBeInTheDocument()
    expect(within(screen.getByRole("navigation", { name: "App" })).getAllByRole("link")).toHaveLength(5)
  })
})

it("says that changes to its variables wait", async () => {
  await open("harbor-cafe")
  expect(screen.queryByText(/Its variables were changed/)).not.toBeInTheDocument()
  cleanup()
  await backend("/console/projects/harbor-cafe/variables?env=production&app=web", {
    method: "PUT", body: { variables: [{ key: "SITE_NAME", value: "Cafe", secret: false }] },
  })
  await open("harbor-cafe")
  expect(screen.getByText(/Its variables were changed. The app gets them with its next deployment/)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "See the variables" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/variables")
  cleanup()
  // A preview follows the variables of its app, and nothing is done about that here.
  await open("harbor-cafe", { env: "new-menu" })
  expect(screen.queryByText(/Its variables were changed/)).not.toBeInTheDocument()
})

it.each([
  ["every half minute", "", 30],
  ["every few seconds while a backup is restored", "restoring", 3],
  ["every few seconds while a template is installed", "deploying", 3],
])("stays current, %s", async (_, busy, seconds) => {
  vi.useRealTimers() // Only the date is made up in this file.
  vi.useFakeTimers({ now })
  told.busy = busy
  await open("harbor-cafe")
  await act(() => vi.advanceTimersByTimeAsync((seconds - 1) * 1000))
  expect(router.refresh).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(1000))
  expect(router.refresh).toHaveBeenCalledTimes(1)
})
