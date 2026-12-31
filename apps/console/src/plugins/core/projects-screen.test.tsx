import { act, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { ProjectSummary } from "@/contract/projects"
import { handle } from "@/sample/backend"
import { createStore } from "@/sample/store"
import { now } from "@/test/deployments"
import { place, router } from "@/test/navigation"

import type { NumberColumn, Numbers } from "@/components/project/number-source"

import { ProjectList } from "./project-list"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let projects: ProjectSummary[]
beforeEach(() => {
  projects = handle(createStore(now), "GET", "/console/projects", undefined, now).body as ProjectSummary[]
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
  place.search = ""
})
const open = (list = projects) => render(<ProjectList projects={list} newItems={[]} now={now.toISOString()} columns={[]} period="7d" />)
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
  rerender(<ProjectList projects={structuredClone(projects)} newItems={[]} now={now.toISOString()} columns={[]} period="7d" />)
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

const total = (name: string, value: string | null) => ({ name, value, line: [1, 2], label: `${name} per day`, href: "/analytics" })
const visitors: Numbers = {
  totals: [total("Visitors", "2,140"), total("Requests", "9,000")],
  rows: {
    "harbor-cafe": { value: "36", sort: 36, line: [6, 30], label: "Visits per day", phone: "36 visitors" },
    "field-notes": { value: "2,104", sort: 2104, line: [4, 2100], label: "Visits per day", phone: "2,104 visitors" },
    "atlas-docs": { value: "0", sort: 0, line: [0, 0], label: "Visits per day", phone: "0 visitors" },
  },
}
const memory: Numbers = {
  totals: [total("Memory", "1.2 GB"), total("Disk", null)],
  rows: { "harbor-cafe": { value: "820 MB", note: "1.2 CPU", sort: 820, phone: "820 MB of memory" } },
}
const column = (segment: string, label: string, numbers: Promise<Numbers | null>): NumberColumn => ({ segment, label, numbers })
const both = () => [column("visitors", "Visitors", Promise.resolve(visitors)), column("memory", "Memory", Promise.resolve(memory))]

const show = (columns: NumberColumn[], list = projects) =>
  act(async () => render(<ProjectList projects={list} newItems={[]} now={now.toISOString()} columns={columns} period="7d" />))
const names = () => screen.getAllByRole("link").map((l) => l.textContent).filter((name) => projects.some((p) => p.name === name))

it("says what plugins count, for all projects and for each", async () => {
  await show(both())
  expect(within(screen.getByRole("list", { name: "All projects" })).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
    "Visitors2,140", "Requests9,000", "Memory1.2 GB", "Disk-Unknown",
  ])
  expect(screen.getByRole("link", { name: "Requests" })).toHaveAttribute("href", "/analytics")
  expect(row("Harbor Cafe")).toHaveTextContent("Visitors: 36Memory: 820 MB1.2 CPU")
  expect(within(row("Harbor Cafe")).getByRole("img", { name: "Visits per day: 6, 30" })).toBeInTheDocument()
  expect(row("Harbor Cafe")).toHaveTextContent(/36 visitors, 820 MB of memory$/)
})

it("shows none as 0 and what isn't known as a dash", async () => {
  await show(both())
  expect(row("Atlas Docs")).toHaveTextContent("Visitors: 0Memory: -Unknown")
  expect(row("Atlas Docs")).toHaveTextContent(/0 visitors$/)
  expect(row("Old Journal")).toHaveTextContent("Visitors: -UnknownMemory: -Unknown")
})

it("isn't confused by a project called after something every object has", async () => {
  await show(both(), [{ ...projects[0], slug: "constructor", name: "Builder" }])
  expect(row("Builder")).toHaveTextContent("Visitors: -UnknownMemory: -Unknown")
})

it("keeps the rest when one of them can't be read", async () => {
  await show([column("visitors", "Visitors", Promise.resolve(null)), both()[1]])
  expect(screen.getByText("Visitors couldn't be read now.")).toBeInTheDocument()
  expect(screen.getByText("1.2 GB")).toBeInTheDocument()
  expect(row("Harbor Cafe")).toHaveTextContent("Visitors: -UnknownMemory: 820 MB")
})

it("shows the projects before their numbers, also when sorted by them", async () => {
  place.search = "sort=visitors"
  let arrive: (numbers: Numbers) => void = () => {}
  await show([column("visitors", "Visitors", new Promise((resolve) => { arrive = resolve }))])
  expect(names()).toEqual(projects.map((p) => p.name))
  await act(async () => arrive(visitors))
  expect(names().slice(0, 3)).toEqual(["Field Notes", "Harbor Cafe", "Atlas Docs"])
})

const never = () => new Promise<Numbers | null>(() => {})
const list = (columns: NumberColumn[], period: "7d" | "30d", of = projects) => (
  <ProjectList projects={of} newItems={[]} now={now.toISOString()} columns={columns} period={period} />
)

it("shows what is new with the projects at once, and the numbers it has until others come", async () => {
  const { rerender } = await show(both())
  const deploying = projects.map((p) => (p.slug === "harbor-cafe" ? { ...p, name: "Harbor Bistro" } : p))
  await act(async () => rerender(list([column("visitors", "Visitors", never()), column("memory", "Memory", never())], "7d", deploying)))
  expect(row("Harbor Bistro")).toHaveTextContent("Visitors: 36Memory: 820 MB")
  expect(screen.getByText("2,140")).toBeInTheDocument()
})

it("doesn't call the numbers of one period those of another", async () => {
  const { rerender } = await show(both())
  await act(async () => rerender(list([column("visitors", "Visitors", never()), column("memory", "Memory", never())], "30d")))
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page")
  expect(screen.queryByText("2,140")).not.toBeInTheDocument()
  expect(row("Harbor Cafe")).not.toHaveTextContent("36")
})

it("takes an answer that comes after the next question, but never an older one over a newer", async () => {
  const arrive: ((numbers: Numbers) => void)[] = []
  const later = () => column("visitors", "Visitors", new Promise((resolve) => { arrive.push(resolve) }))
  const { rerender } = await show([later()])
  await act(async () => rerender(list([later()], "7d")))
  await act(async () => arrive[0](visitors))
  expect(row("Harbor Cafe")).toHaveTextContent("Visitors: 36")
  await act(async () => rerender(list([later()], "7d")))
  const newest = { ...visitors, rows: { "harbor-cafe": { value: "40", sort: 40, phone: "40 visitors" } } }
  await act(async () => arrive[2](newest))
  await act(async () => arrive[1](visitors))
  expect(row("Harbor Cafe")).toHaveTextContent("Visitors: 40")
})

it("says so when the answer breaks off", async () => {
  await show([column("visitors", "Visitors", Promise.reject(new Error("gone")))])
  expect(screen.getByText("Visitors couldn't be read now.")).toBeInTheDocument()
})

it("keeps the same rows when the order changes, so nothing arrives twice", async () => {
  place.search = "sort=visitors"
  let arrive: (numbers: Numbers) => void = () => {}
  await show([column("visitors", "Visitors", new Promise((resolve) => { arrive = resolve }))])
  const before = row("Harbor Cafe")
  await act(async () => arrive(visitors))
  expect(row("Harbor Cafe")).toBe(before)
})

it("sorts by a number, the unknown last and by name", async () => {
  place.search = "sort=visitors"
  await show(both())
  expect(names()).toEqual(["Field Notes", "Harbor Cafe", "Atlas Docs", "Old Journal", "Spring Campaign"])
  expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveValue("visitors")
  expect(screen.getByRole("link", { name: "30 days" })).toHaveAttribute("href", "/projects?sort=visitors&period=30d")
})

it("keeps the order in the address", async () => {
  place.search = "period=30d"
  await show(both())
  const sort = screen.getByRole("combobox", { name: "Sort by" })
  await userEvent.selectOptions(sort, "Memory")
  expect(window.location.search).toBe("?period=30d&sort=memory")
  await userEvent.selectOptions(sort, "Name")
  expect(window.location.search).toBe("?period=30d")
})

it("sorts by name when the address asks for something else", async () => {
  place.search = "sort=wisdom"
  await show(both())
  expect(names()).toEqual(projects.map((p) => p.name))
  expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveValue("name")
})

it("leaves the totals alone while searching", async () => {
  await show(both())
  await userEvent.type(screen.getByRole("searchbox", { name: "Find a project" }), "harb")
  expect(names()).toEqual(["Harbor Cafe"])
  expect(screen.getByText("2,140")).toBeInTheDocument()
})

it("is as before without plugins that count", () => {
  open()
  expect(screen.queryByRole("list", { name: "All projects" })).not.toBeInTheDocument()
  expect(screen.queryByRole("navigation", { name: "Period" })).not.toBeInTheDocument()
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument()
})
