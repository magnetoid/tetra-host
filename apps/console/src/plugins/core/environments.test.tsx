import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { ProjectDetail } from "@/contract/projects"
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

async function open(project: string) {
  const page = await SectionPage({ params: Promise.resolve({ project, section: "general" }), searchParams: Promise.resolve({}) })
  return renderServer(<>{page}<Toaster /></>)
}
const envs = async (project: string) =>
  (await backend<ProjectDetail>(`/console/projects/${project}`)).environments.map((e) => `${e.slug} ${e.kind}`)

it("lists the environments and adds one", async () => {
  await open("atlas-docs")
  const part = within(screen.getByRole("region", { name: "Environments" }))
  expect(part.getAllByRole("listitem").map((l) => l.querySelector("[data-name]")?.textContent)).toEqual(["Production", "Staging"])
  await userEvent.type(part.getByLabelText("New environment"), "QA")
  await userEvent.click(part.getByRole("button", { name: "Add environment" }))
  expect(api).toHaveBeenCalledWith("/console/projects/atlas-docs/environments", { method: "POST", body: { name: "QA" } })
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/overview?env=qa"))
  expect(await envs("atlas-docs")).toEqual(["production production", "staging staging", "qa staging"])
})

it("deletes a preview with its app after asking", async () => {
  await open("harbor-cafe")
  const part = within(screen.getByRole("region", { name: "Environments" }))
  await userEvent.click(part.getByRole("button", { name: "Delete new-menu" }))
  const ask = await screen.findByRole("alertdialog", { name: "Delete the preview new-menu?" })
  await userEvent.click(within(ask).getByRole("button", { name: "Delete preview" }))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/environments/new-menu", { method: "DELETE" })
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(await envs("harbor-cafe")).toEqual(["production production"])
})

it("says why an environment with apps stays", async () => {
  await open("atlas-docs")
  const part = within(screen.getByRole("region", { name: "Environments" }))
  await userEvent.click(part.getByRole("button", { name: "Delete Staging" }))
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete environment" }))
  expect(await screen.findByText("Move the environment's apps before deleting it.")).toBeInTheDocument()
  expect(part.queryByRole("button", { name: "Delete Production" })).not.toBeInTheDocument()
})
