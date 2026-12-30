import { cleanup, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { UseCard } from "@/contract/usage"
import { api, resetSampleStore } from "@/lib/api-server"
import { appTab } from "@/test/app-pages"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", async () => (await import("@/test/list-view")).listView)

const answers = vi.hoisted(() => ({ card: null as object | null, asked: [] as string[] }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      if (!path.includes("/cards/usage")) return real.api(path, init)
      answers.asked.push(path)
      return answers.card ?? real.api(path, init)
    },
  }
})

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  Object.assign(answers, { card: null, asked: [] })
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const open = async (project: string, search: Record<string, string> = {}) =>
  renderServer(await TabPage({ params: Promise.resolve({ project, tab: "overview" }), searchParams: Promise.resolve(search) }))
const card = () => within(screen.getByRole("heading", { name: "What it uses" }).closest("section")!)
const rows = () => card().getAllByRole("listitem").map((l) => l.textContent)

it("has a row for each service of the environment, and leads to all use", async () => {
  await open("harbor-cafe")
  expect(rows()).toEqual([
    expect.stringMatching(/^webMemory \d+ MBMost at once \d+ MBProcessor 0\.\d+ CPUDisk \d+ MBTraffic /),
    expect.stringMatching(/^databaseMemory .*Traffic -unknown$/),
    // The most of each at its own moment has no sum.
    expect.stringMatching(/^All togetherMemory [^M]*MBProcessor /),
  ])
  expect(card().getByRole("link", { name: "See all use" })).toHaveAttribute("href", "/usage?period=24h")
})

it("is there in staging and on the map, but not in a preview or without services", async () => {
  await open("atlas-docs", { env: "staging" })
  expect(answers.asked).toEqual(["/console/projects/atlas-docs/cards/usage?env=staging"])
  expect(rows().length).toBeGreaterThan(1)
  cleanup()
  await open("harbor-cafe", { view: "map" })
  expect(rows()).toHaveLength(3)
  cleanup()
  await open("harbor-cafe", { env: "new-menu" })
  expect(screen.queryByText("What it uses")).not.toBeInTheDocument()
  cleanup()
  await open("spring-campaign")
  expect(screen.queryByText("What it uses")).not.toBeInTheDocument()
})

it("shows only the app on its own page", async () => {
  renderServer(await appTab("atlas-docs", "overview", { app: "api" }))
  await screen.findByRole("heading", { name: "What it uses" })
  expect(answers.asked).toEqual(["/console/projects/atlas-docs/cards/usage?app=api"])
  expect(card().queryByRole("list")).not.toBeInTheDocument()
  expect(card().getByText("Memory").parentElement).toHaveTextContent(/^Memory \d+ MB$/)
})

it("says when nothing is measured yet, and shows nothing known as nothing", async () => {
  const none = { memory: null, memoryMost: null, cpu: null, disk: null, traffic: null }
  const service = { name: "web", ref: "web", kind: "app", environment: "Production" }
  answers.card = { services: [{ ...service, ...none }], total: null } satisfies object
  await open("field-notes")
  expect(card().getByText("Not measured yet. The first numbers come within a few minutes.")).toBeInTheDocument()
  cleanup()
  answers.card = { services: [{ ...service, ...none, memory: 0, cpu: 0 }], total: null } satisfies object
  await open("field-notes")
  expect(rows()).toEqual(["webMemory 0 MBMost at once -unknownProcessor 0 CPUDisk -unknownTraffic -unknown"])
})

it("goes with its plugin", async () => {
  await api("/plugins/usage", { method: "PUT", body: { enabled: false } })
  await open("harbor-cafe")
  expect(screen.queryByText("What it uses")).not.toBeInTheDocument()
})

it("answers for an app of this environment only", async () => {
  const seen = await api<UseCard>("/console/projects/atlas-docs/cards/usage?app=web")
  expect(seen.total).toBeNull()
  expect(seen.services.map((s) => s.environment)).toEqual(["Production"])
  await expect(api("/console/projects/atlas-docs/cards/usage?app=nope")).rejects.toThrow()
})
