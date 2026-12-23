import { screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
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

const project = async (slug: string, search: Record<string, string> = {}) =>
  renderServer(await TabPage({ params: Promise.resolve({ project: slug, tab: "activity" }), searchParams: Promise.resolve(search) }))
const team = async (search: Record<string, string> = {}) =>
  renderServer(await MenuPage({ params: Promise.resolve({ menu: "activity" }), searchParams: Promise.resolve(search) }))
const views = () =>
  within(screen.getByRole("navigation", { name: "What to show" })).getAllByRole("link")
    .map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])

describe("a project's Activity", () => {
  it("opens with the app's log", async () => {
    await project("harbor-cafe")
    expect(views()).toEqual([
      ["App log", "/projects/harbor-cafe/activity", "page"],
      ["Changes", "/projects/harbor-cafe/activity?view=changes", null],
    ])
    expect(screen.getByRole("region", { name: "Output" })).toBeInTheDocument()
    await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringMatching(/^\/console\/projects\/harbor-cafe\/logs\?/)))
  })

  it("shows only what changed in this project", async () => {
    await project("harbor-cafe", { view: "changes" })
    expect(views().map((v) => v[2])).toEqual([null, "page"])
    expect(screen.getByText("turned on deploys on push for harbor-cafe-web")).toBeInTheDocument()
    expect(screen.getByText("added the domain harbor-cafe.example")).toBeInTheDocument()
    expect(screen.queryByText(/atlas-docs/)).not.toBeInTheDocument()
    expect(screen.queryByRole("region", { name: "Output" })).not.toBeInTheDocument()
    // Changes are the whole project's, so there is no app to pick.
    expect(screen.queryByRole("button", { name: /^App:/ })).not.toBeInTheDocument()
  })

  it("keeps the environment and the view when either changes", async () => {
    await project("atlas-docs", { env: "staging", app: "api" })
    expect(views()[1][1]).toBe("/projects/atlas-docs/activity?env=staging&app=api&view=changes")
  })

  it("has only changes while there is no app", async () => {
    await project("spring-campaign")
    expect(screen.queryByRole("navigation", { name: "What to show" })).not.toBeInTheDocument()
    expect(screen.getByText("Nothing has happened yet")).toBeInTheDocument()
  })
})

describe("the team's Activity", () => {
  it("opens with the changes", async () => {
    await team()
    expect(views()).toEqual([["Changes", "/activity", "page"], ["App log", "/activity?view=log", null]])
    expect(screen.getByText("changed variables of atlas-docs-api")).toBeInTheDocument()
  })

  it("asks for a project before it shows a log", async () => {
    await team({ view: "log" })
    expect(screen.getByRole("button", { name: "Project: Choose a project" })).toBeInTheDocument()
    expect(screen.queryByRole("region", { name: "Output" })).not.toBeInTheDocument()
    expect(api).not.toHaveBeenCalled()
  })

  it("shows the log of the chosen project's main app", async () => {
    await team({ view: "log", project: "harbor-cafe" })
    expect(screen.getByRole("button", { name: "Project: Harbor Cafe" })).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "Output" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Open in the project" })).toHaveAttribute("href", "/projects/harbor-cafe/activity")
  })

  it("asks again when the project is gone", async () => {
    await team({ view: "log", project: "gone" })
    expect(screen.getByRole("button", { name: "Project: Choose a project" })).toBeInTheDocument()
  })
})
