import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

async function open(project: string, search: Record<string, string> = {}) {
  const page = await SectionPage({ params: Promise.resolve({ project, section: "volumes" }), searchParams: Promise.resolve(search) })
  return renderServer(page)
}

it("lists where the app keeps its data", async () => {
  await open("field-notes")
  expect(screen.getByRole("heading", { name: "Volumes" })).toBeInTheDocument()
  const rows = within(screen.getByRole("table", { name: "Volumes of web" })).getAllByRole("row").slice(1)
  expect(rows.map((r) => within(r).getAllByRole("cell").map((c) => c.textContent))).toEqual([
    ["/app/uploads", "field-notes_uploads", "app"],
    ["/app/config.json", "A file from the server, read only", "app"],
  ])
  expect(screen.getByText(/stay when the app restarts or is deployed again/)).toBeInTheDocument()
})

it("says when an app keeps nothing", async () => {
  await open("harbor-cafe")
  expect(screen.getByText("web keeps no data of its own: everything is lost when it restarts, except what it saves in a database.")).toBeInTheDocument()
})
