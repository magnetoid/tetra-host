import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { ProjectDetail } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { GeneralSection } from "./general-section"
import { MoveService } from "./move-service"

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

async function open(slug: string) {
  const project = await backend<ProjectDetail>(`/console/projects/${slug}`)
  return renderServer(<><GeneralSection project={project} app={project.mainApp} searchParams={{}} /><Toaster /></>)
}
const move = () => within(screen.getByRole("region", { name: "Move a service" }))

it("says what the main app is for", async () => {
  await open("atlas-docs")
  expect(screen.getByLabelText("Main app"))
    .toHaveAccessibleDescription("Visit site and the newest log lines on Overview are about this app.")
})

it("moves a service to another environment", async () => {
  await open("atlas-docs")
  await userEvent.selectOptions(move().getByLabelText("Service"), "db-cache")
  expect(move().getByLabelText("Project")).toHaveValue("atlas-docs")
  await userEvent.selectOptions(move().getByLabelText("Environment"), "atlas-docs:staging")
  await userEvent.click(move().getByRole("button", { name: "Move" }))
  expect(api).toHaveBeenCalledWith("/console/projects/atlas-docs/services/db-cache/move?env=production", {
    method: "POST", body: { environment: "atlas-docs:staging" },
  })
  expect(await screen.findByText("cache is in Atlas Docs, Staging now.")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})

it("move_lists_blocking_variables", async () => {
  await open("harbor-cafe")
  await userEvent.selectOptions(move().getByLabelText("Service"), "db-harbor")
  await userEvent.selectOptions(move().getByLabelText("Project"), "atlas-docs")
  await waitFor(() => expect(move().getByLabelText("Environment")).toHaveValue("atlas-docs:production"))
  await userEvent.click(move().getByRole("button", { name: "Move" }))
  const alert = within(await move().findByRole("alert"))
  expect(alert.getByText("Change these variables first: they only work inside one environment.")).toBeInTheDocument()
  expect(alert.getByRole("link", { name: "web DATABASE_URL" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/variables")
})

it("picks another service once the one moved is gone", async () => {
  const before = await backend<ProjectDetail>("/console/projects/atlas-docs")
  const projects = [{ slug: "atlas-docs", name: "Atlas Docs" }]
  const { rerender } = render(<><MoveService project={before} projects={projects} /><Toaster /></>)
  await userEvent.selectOptions(move().getByLabelText("Service"), "db-cache")
  await userEvent.selectOptions(move().getByLabelText("Environment"), "atlas-docs:staging")
  await userEvent.click(move().getByRole("button", { name: "Move" }))
  await screen.findByText("cache is in Atlas Docs, Staging now.")
  const after = await backend<ProjectDetail>("/console/projects/atlas-docs")
  rerender(<><MoveService project={after} projects={projects} /><Toaster /></>)
  // A second Move sends the one shown, not the one that left.
  await userEvent.click(move().getByRole("button", { name: "Move" }))
  expect(api).toHaveBeenLastCalledWith("/console/projects/atlas-docs/services/web/move?env=production", {
    method: "POST", body: { environment: "atlas-docs:staging" },
  })
})

it("can't move a service to where it is", async () => {
  await open("atlas-docs")
  await userEvent.selectOptions(move().getByLabelText("Service"), "db-cache")
  expect(move().getByRole("button", { name: "Move" })).toBeDisabled()
})
