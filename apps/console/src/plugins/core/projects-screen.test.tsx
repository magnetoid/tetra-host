import { act, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { ProjectSummary } from "@/contract/projects"
import { handle } from "@/sample/backend"
import { createStore } from "@/sample/store"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"

import { ProjectList } from "./project-list"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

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

it("says when the last deployment failed, and what still runs", () => {
  open()
  expect(row("Field Notes")).toHaveTextContent(/Import notes from a fileBuild failed 15 Dec, 02:24\. The version from 7 Dec still runs$/)
  expect(row("Field Notes").querySelector("[aria-hidden]")).toHaveClass("bg-status-err")
})

it("says when the version that failed is the one that is live", () => {
  open(projects.map((p) => ({ ...p, problems: p.problems.map((one) => ({ ...one, what: "Didn't answer after it went live", still: null })) })))
  expect(row("Field Notes")).toHaveTextContent(/Didn't answer after it went live 15 Dec, 02:24$/)
})

it("doesn't say live when the server couldn't be asked", () => {
  open(projects.map((p) => ({ ...p, state: "unknown", problems: p.problems.map((one) => ({ ...one, still: null })) })))
  expect(row("Harbor Cafe")).toHaveTextContent("Can't be checked now")
  expect(row("Field Notes")).toHaveTextContent(/Can't be checked now\. Build failed 15 Dec, 02:24$/)
  expect(screen.queryByText(/[Ll]ive since|still runs/)).not.toBeInTheDocument()
})

it("names another service that has a problem, and keeps the dot of the app that visitors see", () => {
  const crashes = { what: "Keeps crashing", at: null, deployment: "", still: null, service: "main-db", kind: "database" as const, ref: "db-1", main: false }
  const failed = { ...crashes, service: "worker", kind: "app" as const, ref: "worker", what: "Build failed", at: "2026-10-02T14:05:00Z", deployment: "d0" }
  open(projects.map((p) => (p.slug === "harbor-cafe" ? { ...p, problems: [crashes, failed] } : p)))
  expect(row("Harbor Cafe")).toHaveTextContent(/Live since 13 Dec.*main-db: keeps crashingworker: build failed 2 Oct, 14:05$/)
  expect(row("Harbor Cafe").querySelector("[aria-hidden]")).toHaveClass("bg-status-ok")
})

it("shows what is known about an imported project", () => {
  open()
  expect(row("Old Journal")).toHaveTextContent("Imported version")
  expect(row("Old Journal")).toHaveTextContent("Live since 4 Dec")
})

it("says when nothing was deployed or something is on its way", () => {
  projects[0].deployments.unshift({ ...projects[0].deployments[0], id: "new", status: "building", liveAt: null })
  projects[0].busy = "deploying"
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
