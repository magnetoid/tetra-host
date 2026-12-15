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
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }) }))

let projects: ProjectSummary[]
beforeEach(() => {
  projects = handle(createStore(now), "GET", "/console/projects", undefined, now).body as ProjectSummary[]
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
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

it("keeps up while something is on its way, and only then", () => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  const { unmount } = open()
  act(() => vi.advanceTimersByTime(10_000))
  expect(router.refresh).not.toHaveBeenCalled()
  unmount()
  projects[0].deployments.unshift({ ...projects[0].deployments[0], id: "new", status: "building", liveAt: null })
  open()
  act(() => vi.advanceTimersByTime(3_500))
  expect(router.refresh).toHaveBeenCalledTimes(1)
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

it("says that projects aren't there yet", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  const capabilities = handle(createStore(now), "GET", "/meta/capabilities", undefined, now).body
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(capabilities)))
  await renderServer(await ProjectsScreen())
  expect(screen.getByRole("heading", { level: 1, name: "Projects" })).toBeInTheDocument()
  expect(screen.getByRole("heading", { level: 2, name: "Your projects" })).toBeInTheDocument()
  expect(screen.getByText("This screen isn't built yet.")).toBeInTheDocument()
  expect(screen.queryByRole("link")).not.toBeInTheDocument()
})
