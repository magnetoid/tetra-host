import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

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

async function open(project: string) {
  const page = await SectionPage({ params: Promise.resolve({ project, section: "git" }), searchParams: Promise.resolve({}) })
  return renderServer(<>{page}<Toaster /></>)
}
const PATH = "/console/projects/spring-campaign/settings/git/pushes?env=production&app=landing"

it("turns on deploys on push and shows the secret once", async () => {
  await backend("/console/projects/spring-campaign/apps", { method: "POST", body: { name: "landing", repository: "github.com/northlight/landing", branch: "main" } })
  await open("spring-campaign")
  const part = within(screen.getByRole("region", { name: "Deploy on push" }))
  expect(part.getByText(/aren't deployed on their own/)).toBeInTheDocument()
  await userEvent.click(part.getByRole("checkbox", { name: "Also make a preview of each other branch" }))
  await userEvent.click(part.getByRole("button", { name: "Deploy on each push" }))
  expect(api).toHaveBeenCalledWith(PATH, { method: "POST", body: { previews: false } })
  const shown = await screen.findByRole("alertdialog", { name: "Add this webhook on GitHub" })
  expect(within(shown).getByText(/https:\/\/panel\.example\/api\/v1\/webhooks\/github\//)).toBeInTheDocument()
  expect(within(shown).getByRole("button", { name: "Copy secret" })).toBeInTheDocument()
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
})

it("turns them off after asking", async () => {
  await open("harbor-cafe")
  const part = within(screen.getByRole("region", { name: "Deploy on push" }))
  expect(part.getByText("Each push to main is deployed. Other branches get a preview.")).toBeInTheDocument()
  await userEvent.click(part.getByRole("button", { name: "Stop deploying on push" }))
  const ask = await screen.findByRole("alertdialog", { name: "Stop deploying on push?" })
  await userEvent.click(within(ask).getByRole("button", { name: "Stop deploying on push" }))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/settings/git/pushes?env=production&app=web", { method: "DELETE" })
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect((await backend<{ pushes: string }>("/console/projects/harbor-cafe/settings/git?app=web")).pushes).toBe("no")
})
