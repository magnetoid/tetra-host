import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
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

async function open(project: string) {
  const page = await SectionPage({ params: Promise.resolve({ project, section: "cron-jobs" }), searchParams: Promise.resolve({}) })
  return renderServer(<>{page}<Toaster /></>)
}
const jobs = () => within(screen.getByRole("list", { name: "Cron jobs" })).getAllByRole("listitem")
const adding = () => within(screen.getByRole("region", { name: "Add a cron job" }))

it("lists the project's jobs in words, with their last runs", async () => {
  await open("harbor-cafe")
  expect(within(jobs()[0]).getByText("Every day at 10:00 (0 10 * * *)")).toBeInTheDocument()
  expect(within(jobs()[1]).getByText(/^Last run failed: Answered 500/)).toBeInTheDocument()
  await userEvent.click(within(jobs()[0]).getByText("Last runs"))
  expect(await within(jobs()[0]).findAllByText(/: worked, Answered 200, \d+ ms$/)).toHaveLength(6)
})

it("adds a job, explaining the schedule as it is typed", async () => {
  await open("spring-campaign")
  expect(screen.getByText("No cron jobs in this project yet.")).toBeInTheDocument()
  await userEvent.type(adding().getByLabelText("Name"), "Nightly report")
  await userEvent.type(adding().getByLabelText("Schedule"), "0 3 * * *")
  expect(adding().getByText("Every day at 03:00")).toBeInTheDocument()
  await userEvent.type(adding().getByLabelText("Address to open"), "https://spring.example/report")
  await userEvent.selectOptions(adding().getByLabelText("Method"), "POST")
  await userEvent.click(adding().getByRole("button", { name: "Add cron job" }))
  expect(await screen.findByText("Nightly report")).toBeInTheDocument()
  expect(api).toHaveBeenCalledWith("/console/projects/spring-campaign/cron-jobs", {
    method: "POST", body: { name: "Nightly report", schedule: "0 3 * * *", url: "https://spring.example/report", method: "POST" },
  })
  expect(adding().getByLabelText("Name")).toHaveValue("")
})

it("shows the backend's reason when it refuses a schedule", async () => {
  await open("spring-campaign")
  await userEvent.type(adding().getByLabelText("Name"), "Odd")
  await userEvent.type(adding().getByLabelText("Schedule"), "a b c d e")
  await userEvent.type(adding().getByLabelText("Address to open"), "https://spring.example/odd")
  await userEvent.click(adding().getByRole("button", { name: "Add cron job" }))
  expect(await adding().findByRole("alert")).toHaveTextContent("Write the schedule as five parts: minute, hour, day, month and weekday.")
})

it("changes, pauses and removes a job", async () => {
  await open("harbor-cafe")
  await userEvent.click(within(jobs()[0]).getByRole("button", { name: "Edit" }))
  const schedule = within(jobs()[0]).getByLabelText("Schedule")
  await userEvent.clear(schedule)
  await userEvent.type(schedule, "0 9 * * 1-5")
  await userEvent.click(within(jobs()[0]).getByRole("button", { name: "Save" }))
  expect(await within(jobs()[0]).findByText("Every weekday at 09:00 (0 9 * * 1-5)")).toBeInTheDocument()

  await userEvent.click(within(jobs()[0]).getByRole("button", { name: "Pause" }))
  expect(await within(jobs()[0]).findByText("Paused")).toBeInTheDocument()

  await userEvent.click(within(jobs()[1]).getByRole("button", { name: "Remove" }))
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove cron job" }))
  expect(await screen.findByText("Clear old bookings is removed.")).toBeInTheDocument()
  expect(jobs()).toHaveLength(1)
})

it("moves a job of no project here", async () => {
  await open("atlas-docs")
  const unlinked = screen.getByRole("region", { name: "Cron jobs in no project" })
  await userEvent.click(within(unlinked).getByRole("button", { name: "Move here" }))
  expect(await screen.findByText("Rebuild the sitemap is now in this project.")).toBeInTheDocument()
  expect(jobs()).toHaveLength(1)
})
