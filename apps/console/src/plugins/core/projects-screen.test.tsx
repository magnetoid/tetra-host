import { act, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { ProjectSummary } from "@/contract/projects"
import { handle } from "@/sample/backend"
import { createStore } from "@/sample/store"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { ProjectList } from "./project-list"
import { ProjectsScreen } from "./projects-screen"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => name === "tetra_host_console_session" ? { value: "a-token" } : undefined }),
  headers: async () => new Headers(),
}))

let projects: ProjectSummary[]
beforeEach(() => {
  projects = handle(createStore(now), "GET", "/console/projects", undefined, now).body as ProjectSummary[]
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})
const open = (list = projects) => render(<ProjectList projects={list} newItems={[]} now={now.toISOString()} />)
const row = (name: string) => screen.getByRole("link", { name }).closest("li")!

it("has a row for each project with its address and last change", () => {
  open()
  expect(screen.getAllByRole("listitem")).toHaveLength(5)
  expect(screen.getByRole("link", { name: "Harbor Cafe" })).toHaveAttribute("href", "/projects/harbor-cafe")
  expect(row("Harbor Cafe")).toHaveTextContent("harbor-cafe.example")
  expect(row("Harbor Cafe")).toHaveTextContent("Christmas opening hours")
  expect(row("Harbor Cafe")).toHaveTextContent("Live since 13 Dec")
})

it("says when the last deployment failed", () => {
  open()
  expect(row("Field Notes")).toHaveTextContent("Failed 15 Dec, old version still live")
})

it("says when the version that failed is the one that is live", () => {
  open(projects.map((p) => ({ ...p, deployments: p.deployments.map((d) => (d.status === "error" ? { ...d, liveAt: d.createdAt } : d)) })))
  expect(row("Field Notes")).toHaveTextContent("Failed 15 Dec, still live")
  expect(row("Field Notes")).not.toHaveTextContent("old version")
})

it("doesn't say live when the server couldn't be asked", () => {
  open(projects.map((p) => ({ ...p, state: "unknown" })))
  expect(row("Harbor Cafe")).toHaveTextContent("Deployed 13 Dec")
  expect(row("Field Notes")).toHaveTextContent(/Failed 15 Dec$/)
  expect(screen.queryByText(/[Ll]ive since|still live/)).not.toBeInTheDocument()
})

it("shows what is known about an imported project", () => {
  open()
  expect(row("Old Journal")).toHaveTextContent("Imported version")
  expect(row("Old Journal")).toHaveTextContent("Live since 4 Dec")
})

it("says when nothing was deployed or something is on its way", () => {
  projects[0].deployments.unshift({ ...projects[0].deployments[0], id: "new", status: "building", liveAt: null })
  open()
  expect(within(row("Spring Campaign")).getByText("Nothing deployed yet")).toBeInTheDocument()
  expect(row("Harbor Cafe")).toHaveTextContent("Deploying now")
})

it("stays current, and keeps up while something is on its way", async () => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  const { unmount } = open()
  await act(() => vi.advanceTimersByTimeAsync(29_000))
  expect(router.refresh).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(1000))
  expect(router.refresh).toHaveBeenCalledTimes(1)
  unmount()
  projects[0].deployments.unshift({ ...projects[0].deployments[0], id: "new", status: "building", liveAt: null })
  open()
  await act(() => vi.advanceTimersByTimeAsync(3000))
  expect(router.refresh).toHaveBeenCalledTimes(2)
})

it("keeps what is typed when the page is read again", async () => {
  const { rerender } = open()
  const find = screen.getByRole("searchbox", { name: "Find a project" })
  await userEvent.type(find, "harb")
  rerender(<ProjectList projects={structuredClone(projects)} newItems={[]} now={now.toISOString()} />)
  expect(find).toHaveValue("harb")
  expect(screen.getAllByRole("listitem")).toHaveLength(1)
})

it("finds projects by name and address", async () => {
  open()
  const find = screen.getByRole("searchbox", { name: "Find a project" })
  await userEvent.type(find, "ATLAS")
  expect(screen.getAllByRole("listitem")).toHaveLength(1)
  await userEvent.clear(find)
  await userEvent.type(find, "notes.example")
  expect(screen.getByRole("link", { name: "Field Notes" })).toBeInTheDocument()
  await userEvent.type(find, "zzz")
  expect(screen.getByText("No project matches that name.")).toBeInTheDocument()
})

it("helps with the first project", () => {
  open([])
  expect(screen.getByRole("link", { name: "Add your first project" })).toHaveAttribute("href", "/new/project")
})

it("shows and searches imported projects alongside native projects", async () => {
  render(<ProjectList projects={projects} imports={[{ id: "trial-1", project: "Trial Shop", state: "staged", services: [], volumes: [], actions: [] }]} newItems={[]} now={now.toISOString()} />)
  const imported = screen.getByRole("button", { name: /^Trial Shop/ })
  expect(imported).toHaveTextContent("staged")
  expect(row("Harbor Cafe")).toBeInTheDocument()
  await userEvent.type(screen.getByRole("searchbox", { name: "Find a project" }), "trial")
  expect(imported).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Harbor Cafe" })).not.toBeInTheDocument()
})


it("reads import runs through the authenticated server helper and distinguishes plans with the same name", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  vi.stubEnv("BACKEND_API_BASE_URL", "http://backend.test/api/v1")
  const planned = { id: "plan-1", project: "Trial Shop", state: "planned", services: [], volumes: [], actions: [] }
  const fetch = vi.fn(async (url: URL) => {
    switch (url.pathname) {
      case "/api/v1/console/projects": return Response.json(projects)
      case "/api/v1/console/imports": return Response.json([planned, { ...planned, id: "plan-2" }])
      case "/api/v1/meta/capabilities": return Response.json({ items: {} })
      default: throw new Error(`Unexpected URL: ${url}`)
    }
  })
  vi.stubGlobal("fetch", fetch)
  await renderServer(<ProjectsScreen />)
  expect(fetch).toHaveBeenCalledWith(new URL("http://backend.test/api/v1/console/imports"), expect.objectContaining({
    method: "GET", cache: "no-store", headers: expect.objectContaining({ Authorization: "Bearer a-token" }),
  }))
  for (const id of ["plan-1", "plan-2"]) {
    const plan = screen.getByRole("button", { name: new RegExp(`Trial Shop.*${id}.*planned`) })
    expect(plan).not.toHaveTextContent(/imported/i)
  }
  expect(row("Harbor Cafe")).toBeInTheDocument()
})
