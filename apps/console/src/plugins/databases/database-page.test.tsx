import { act, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import ServicePage from "@/app/(console)/projects/[project]/[tab]/[id]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { now } from "@/test/deployments"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const told = vi.hoisted(() => ({ how: null as object | null }))
const restored = vi.hoisted(() => ({ last: null as object | null }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      const answer = await real.api(path, init)
      if (restored.last && path.endsWith("/backups")) {
        const [newest, ...older] = answer as object[]
        return [{ ...newest, ...restored.last }, ...older]
      }
      if (!told.how || !/^\/console\/projects\/[^/]+$/.test(path)) return answer
      const project = answer as { services: { kind: string }[] }
      return { ...project, services: project.services.map((s) => (s.kind === "database" ? { ...s, ...told.how } : s)) }
    },
  }
})

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  told.how = null
  restored.last = null
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

async function open(project: string, id: string) {
  const page = await ServicePage({
    params: Promise.resolve({ project, tab: "databases", id }),
    searchParams: Promise.resolve({}),
  })
  return renderServer(<>{page}<Toaster /></>)
}

it("shows what it is and its backups, and no connection details until asked", async () => {
  await open("harbor-cafe", "db-harbor")
  expect(screen.getByRole("heading", { name: "database", level: 2 })).toBeInTheDocument()
  expect(screen.getByText("PostgreSQL 17")).toBeInTheDocument()
  expect(screen.getByText("Running")).toBeInTheDocument()
  expect(within(screen.getByRole("region", { name: "Backups" })).getAllByRole("listitem")).toHaveLength(3)
  expect(screen.queryByText(/sample-harbor-password/)).not.toBeInTheDocument()
  expect(api).not.toHaveBeenCalled()
})

it("shows connection details when asked, with the password hidden", async () => {
  await open("harbor-cafe", "db-harbor")
  await userEvent.click(screen.getByRole("button", { name: "Show connection details" }))
  expect(api).toHaveBeenCalledWith("/databases/db-harbor/connection")
  const details = within(await screen.findByRole("region", { name: "Connection" }))
  expect(details.getByText("database:5432")).toBeInTheDocument()
  expect(details.queryByText(/sample-harbor-password/)).not.toBeInTheDocument()
  await userEvent.click(details.getByRole("button", { name: "Show password" }))
  expect(details.getByText("sample-harbor-password")).toBeInTheDocument()
})

it("asks for the name before restoring a backup", async () => {
  await open("harbor-cafe", "db-harbor")
  const backups = within(screen.getByRole("region", { name: "Backups" }))
  await userEvent.click(backups.getAllByRole("button", { name: "Restore" })[0])
  const dialog = within(screen.getByRole("alertdialog"))
  expect(dialog.getByText(/What is in database now is replaced/)).toBeInTheDocument()
  const confirm = dialog.getByRole("button", { name: "Restore" })
  expect(confirm).toBeDisabled()
  await userEvent.type(dialog.getByLabelText("Type database to confirm"), "database")
  await userEvent.click(confirm)
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/databases/db-harbor/backups/b-harbor-3/restore", { method: "POST" }),
  )
  expect(await screen.findByText("Restoring database. It takes a few minutes.")).toBeInTheDocument()
})

it("turns its backup buttons off while a backup is running", async () => {
  await open("atlas-docs", "db-comments")
  expect(screen.getByRole("button", { name: "Back up now" })).toBeDisabled()
  expect(screen.getByText("Backing up now")).toBeInTheDocument()
})

it("says why the last backup failed", async () => {
  await open("atlas-docs", "db-atlas")
  expect(screen.getByText("pg_dump: the connection to the server was lost.")).toBeInTheDocument()
})

it("says a database that can't be backed up can't be", async () => {
  await open("atlas-docs", "db-cache")
  expect(screen.getByText("Redis can't be backed up yet.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Back up now" })).not.toBeInTheDocument()
})

it("backs up now", async () => {
  await open("harbor-cafe", "db-harbor")
  await userEvent.click(screen.getByRole("button", { name: "Back up now" }))
  expect(api).toHaveBeenCalledWith("/databases/db-harbor/backups", { method: "POST" })
  expect(await screen.findByText("Backing up database.")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})

it.each([
  [{ state: "unknown" }, "Can't be checked now"],
  [{ state: "unknown", busy: "starting" }, "Starting"],
  [{ state: "stopped" }, "Stopped"],
  [{ state: "stopped", crashing: true, problems: [{ what: "Keeps crashing", at: null, deployment: "", still: null }] }, "Keeps crashing"],
])("says how it is, as the list does: %j", async (how, words) => {
  told.how = how
  await open("harbor-cafe", "db-harbor")
  expect(screen.getByText(words)).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Show connection details" })).toBeInTheDocument()
})

it("restarts it, and asks before it stops it", async () => {
  await open("harbor-cafe", "db-harbor")
  expect(screen.queryByRole("button", { name: "Start" })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Restart" }))
  expect(api).toHaveBeenCalledWith("/databases/db-harbor/restart", { method: "POST" })
  await userEvent.click(screen.getByRole("button", { name: "Actions for database" }))
  await userEvent.click(screen.getByRole("menuitem", { name: "Stop" }))
  const question = screen.getByRole("alertdialog", { name: "Stop database?" })
  expect(question).toHaveAccessibleDescription("Apps that use it stop working until it is started again.")
  expect(api).not.toHaveBeenCalledWith("/databases/db-harbor/stop", { method: "POST" })
  await userEvent.click(within(question).getByRole("button", { name: "Stop" }))
  expect(api).toHaveBeenCalledWith("/databases/db-harbor/stop", { method: "POST" })
})

it("only starts one that is stopped, and nothing while it is restored", async () => {
  told.how = { state: "stopped" }
  const { unmount } = await open("harbor-cafe", "db-harbor")
  expect(screen.getByRole("button", { name: "Start" })).toBeEnabled()
  expect(screen.queryByRole("button", { name: "Restart" })).not.toBeInTheDocument()
  unmount()
  told.how = { busy: "restoring" }
  await open("harbor-cafe", "db-harbor")
  expect(screen.getByRole("button", { name: "Restart" })).toBeDisabled()
})

it("leads to where the time of its backups is set", async () => {
  await backend("/databases", { method: "POST", body: { name: "fresh", engine: "postgres", version: "17", environment_id: "harbor-cafe:production" } })
  const made = (await backend<{ id: string; name: string }[]>("/databases")).find((d) => d.name === "fresh")!
  await open("harbor-cafe", made.id)
  expect(within(screen.getByText(/^No backups yet/)).getByRole("link", { name: "project's settings" }))
    .toHaveAttribute("href", "/projects/harbor-cafe/settings/schedule")
})

it("connects an app of the environment", async () => {
  await open("harbor-cafe", "db-harbor")
  await userEvent.click(screen.getByRole("button", { name: "Connect" }))
  expect(api).toHaveBeenCalledWith("/databases/db-harbor/link", { method: "POST", body: { project: "web", key: "DATABASE_URL" } })
  expect(await screen.findByText("DATABASE_URL on web now points at this database. Redeploy the app to use it.")).toBeInTheDocument()
})

it("asks for the name before removing it, then goes to Overview", async () => {
  await open("harbor-cafe", "db-harbor")
  await userEvent.click(screen.getByRole("button", { name: "Remove database" }))
  const dialog = within(screen.getByRole("alertdialog"))
  expect(dialog.getByText(/its data and all of its backups/)).toBeInTheDocument()
  await userEvent.type(dialog.getByLabelText("Type database to confirm"), "database")
  await userEvent.click(dialog.getByRole("button", { name: "Remove database" }))
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/services/db-harbor?confirm=database&env=production", {
      method: "DELETE",
    }),
  )
  expect(router.push).toHaveBeenCalledWith("/projects/harbor-cafe/overview")
})

it("says when the database isn't in this project", async () => {
  await open("spring-campaign", "db-harbor")
  expect(screen.getByText("Database not found.")).toBeInTheDocument()
})

it("offers only apps deployed from Git to connect: the others can't use a variable", async () => {
  await open("old-journal", "db-archive")
  expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument()
})

it.each([
  ["psql: the disk is full.", "psql: the disk is full."],
  ["", "The restore failed."],
])("says that the last restore failed, and why", async (reason, shown) => {
  restored.last = { restore_status: "error", restore_error: reason }
  await open("harbor-cafe", "db-harbor")
  const newest = within(screen.getByRole("region", { name: "Backups" })).getAllByRole("listitem")[0]
  expect(within(newest).getByText(shown)).toBeInTheDocument()
})

it("says when a backup was restored", async () => {
  restored.last = { restore_status: "ok", restored_at: "2026-12-14T09:30:00Z" }
  await open("harbor-cafe", "db-harbor")
  expect(screen.getByText(/^Restored on /)).toBeInTheDocument()
})

it("stays current", async () => {
  vi.useFakeTimers({ now })
  await open("harbor-cafe", "db-harbor")
  await act(() => vi.advanceTimersByTimeAsync(29_000))
  expect(router.refresh).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(1000))
  expect(router.refresh).toHaveBeenCalledTimes(1)
})
