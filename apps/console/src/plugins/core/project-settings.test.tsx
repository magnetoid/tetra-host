import { act, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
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

async function open(project: string, section: string, search: Record<string, string> = {}) {
  const page = await SectionPage({ params: Promise.resolve({ project, section }), searchParams: Promise.resolve(search) })
  return renderServer(<>{page}<Toaster /></>)
}
const sections = () =>
  within(screen.getByRole("navigation", { name: "Project settings" })).getAllByRole("link").map((l) => l.textContent)
const save = () => screen.getByRole("button", { name: "Save changes" })

describe("sections", () => {
  it("follow the plugins that are on", async () => {
    const { unmount } = await open("harbor-cafe", "general")
    expect(sections()).toEqual(["General", "Git", "Build", "Health check", "Volumes", "Backups", "Alerts", "Cron jobs"])
    unmount()
    await backend("/plugins/databases", { method: "PUT", body: { enabled: false } })
    await open("harbor-cafe", "general")
    expect(sections()).not.toContain("Backups")
  })

  it("leave out what needs Git for an imported app and for a project without one", async () => {
    const { unmount } = await open("old-journal", "general")
    expect(sections()).toEqual(["General", "Volumes", "Backups", "Alerts", "Cron jobs"])
    unmount()
    await open("spring-campaign", "general")
    expect(sections()).toEqual(["General", "Volumes", "Backups", "Alerts", "Cron jobs"])
  })

  it("explain why when one is opened by its address", async () => {
    const { unmount } = await open("old-journal", "build")
    expect(screen.getByText("Imported from another server. Deploying from Git isn't available for this app.")).toBeInTheDocument()
    unmount()
    await open("spring-campaign", "git")
    expect(screen.getByText("Add an app to put this project online.")).toBeInTheDocument()
  })
})

describe("form", () => {
  it.each([
    ["git", ["Git repository", "Branch to deploy"]],
    ["build", ["Folder", "Build command", "Start command"]],
    ["health-check", ["Page to check", "Give up after"]],
    ["backups", ["Back up every day at", "Keep backups for"]],
    ["alerts", ["Email when the site is down"]],
  ])("shows the fields of %s", async (section, labels) => {
    await open("harbor-cafe", section)
    for (const label of labels) expect(screen.getByLabelText(label)).not.toHaveValue("")
    expect(save()).toBeDisabled()
  })

  it("saves only what changed, for the picked app", async () => {
    await open("atlas-docs", "build", { app: "api" })
    const folder = screen.getByLabelText("Folder")
    await userEvent.clear(folder)
    await userEvent.type(folder, "/api")
    await userEvent.click(save())
    expect(await screen.findByText("Changes saved")).toBeInTheDocument()
    expect(api.mock.calls).toEqual([
      ["/console/projects/atlas-docs/settings/build?env=production&app=api", { method: "PATCH", body: { folder: "/api" } }],
    ])
    expect(folder).toHaveValue("/api")
    expect(save()).toBeDisabled()
    expect(router.refresh).toHaveBeenCalled()
  })

  it("offers a main app only when there is more than one", async () => {
    const { unmount } = await open("harbor-cafe", "general")
    expect(screen.queryByLabelText("Main app")).not.toBeInTheDocument()
    unmount()
    await open("atlas-docs", "general")
    await userEvent.selectOptions(screen.getByLabelText("Main app"), "api")
    await userEvent.click(save())
    expect(await screen.findByText("Changes saved")).toBeInTheDocument()
    expect(api.mock.calls[0][1].body).toEqual({ mainApp: "api" })
  })

  it("can't be saved after a change was taken back", async () => {
    await open("harbor-cafe", "general")
    const name = screen.getByLabelText("Project name")
    await userEvent.type(name, "x")
    expect(save()).toBeEnabled()
    await userEvent.type(name, "{Backspace}")
    expect(save()).toBeDisabled()
  })

  it("shows why it was refused and keeps what was typed", async () => {
    await open("harbor-cafe", "health-check")
    const path = screen.getByLabelText("Page to check")
    await userEvent.clear(path)
    await userEvent.type(path, "health{Enter}")
    expect(await screen.findByRole("alert")).toHaveTextContent("Start the page address with a slash, such as /health.")
    expect(path).toHaveValue("health")
    expect(save()).toBeEnabled()
  })

  it("sends one request for two quick clicks", async () => {
    let answer: (saved: object) => void = () => {}
    api.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    await open("harbor-cafe", "general")
    await userEvent.type(screen.getByLabelText("Project name"), "s")
    await userEvent.dblClick(save())
    expect(api).toHaveBeenCalledTimes(1)
    await act(async () => answer({ name: "Harbor Cafes" }))
  })
})

describe("backups", () => {
  it("are one schedule for every database of the environment", async () => {
    await open("harbor-cafe", "backups")
    expect(screen.getByText("database")).toBeInTheDocument()
    const days = screen.getByLabelText("Keep backups for")
    await userEvent.clear(days)
    await userEvent.type(days, "21")
    await userEvent.click(save())
    expect(await screen.findByText("Changes saved")).toBeInTheDocument()
    expect(api.mock.calls).toEqual([
      ["/databases/schedule?environment_id=harbor-cafe%3Aproduction", { method: "PATCH", body: { days: "21" } }],
    ])
    expect(days).toHaveValue(21)
    expect(save()).toBeDisabled()
  })

  it("say so when the environment has no database", async () => {
    await open("spring-campaign", "backups")
    expect(screen.getByText("No database in this environment yet.")).toBeInTheDocument()
    expect(screen.queryByLabelText("Keep backups for")).not.toBeInTheDocument()
  })
})

it("lists cron jobs with their last result", async () => {
  await open("harbor-cafe", "cron-jobs")
  const jobs = within(screen.getByRole("list", { name: "Cron jobs" })).getAllByRole("listitem").map((l) => l.textContent)
  expect(jobs[0]).toMatch(/^Send table remindersEvery day at 10:00Last run worked, /)
  expect(jobs[1]).toMatch(/^Clear old bookingsEvery Monday at 04:00Last run failed, /)
})

it("says when there are no cron jobs", async () => {
  await open("atlas-docs", "cron-jobs")
  expect(screen.getByText("No cron jobs yet")).toBeInTheDocument()
})

describe("delete project", () => {
  const remove = () => screen.getByRole("button", { name: "Delete project" })

  it("refuses while something is left and says what", async () => {
    await open("harbor-cafe", "general")
    await userEvent.click(remove())
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
    expect(api).not.toHaveBeenCalled()
    const left = within(screen.getByRole("alert"))
    expect(left.getByText("Remove everything in this project first.")).toBeInTheDocument()
    expect(left.getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["web", "/projects/harbor-cafe/overview"], ["database", "/projects/harbor-cafe/overview"],
    ])
  })

  it("asks for the exact name, then goes to Projects", async () => {
    await open("spring-campaign", "general")
    await userEvent.click(remove())
    const dialog = within(screen.getByRole("alertdialog", { name: "Delete Spring Campaign?" }))
    const confirm = dialog.getByRole("button", { name: "Delete project" })
    const name = dialog.getByLabelText("Type Spring Campaign to confirm")
    await userEvent.type(name, "spring campaign{Enter}")
    expect(confirm).toBeDisabled()
    expect(api).not.toHaveBeenCalled()
    await userEvent.clear(name)
    await userEvent.type(name, "Spring Campaign")
    await userEvent.click(confirm)
    expect(api).toHaveBeenCalledWith("/console/projects/spring-campaign", { method: "DELETE" })
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects"))
  })

  it("is sent once, however often Enter is pressed while the page leaves", async () => {
    await open("spring-campaign", "general")
    await userEvent.click(remove())
    await userEvent.type(screen.getByLabelText("Type Spring Campaign to confirm"), "Spring Campaign{Enter}")
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects"))
    await userEvent.type(screen.getByLabelText("Type Spring Campaign to confirm"), "{Enter}")
    expect(api).toHaveBeenCalledTimes(1)
  })

  it("isn't stopped by an app that never ran", async () => {
    const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; services: { everRan: boolean }[] }[] } }).__tetraSample
    store.projects.find((p) => p.slug === "field-notes")!.services[0].everRan = false
    await open("field-notes", "general")
    await userEvent.click(remove())
    expect(screen.getByRole("alertdialog")).toBeInTheDocument()
  })

  it("shows what the server still finds, such as a database whose plugin is off", async () => {
    await backend("/plugins/databases", { method: "PUT", body: { enabled: false } })
    const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; services: { kind: string }[] }[] } }).__tetraSample
    const harbor = store.projects.find((p) => p.slug === "harbor-cafe")!
    harbor.services = harbor.services.filter((s) => s.kind === "database")
    await open("harbor-cafe", "general")
    await userEvent.click(remove())
    await userEvent.type(screen.getByLabelText("Type Harbor Cafe to confirm"), "Harbor Cafe{Enter}")
    expect(await screen.findByRole("link", { name: "database" })).toBeInTheDocument()
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
  })
})
