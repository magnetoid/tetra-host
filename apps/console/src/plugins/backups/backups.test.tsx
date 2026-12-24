import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import SectionPage from "@/app/(console)/projects/[project]/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import { forgetBackups } from "@/sample/backups"
import { setStage, stage } from "@/test/admin"
import { appSettings } from "@/test/app-pages"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
  stage.role = "owner"
})

const open = async (project: string) =>
  renderServer(<>{await SectionPage({ params: Promise.resolve({ project, section: "backups" }), searchParams: Promise.resolve({}) })}<Toaster /></>)
const openApp = async (project: string, search: Record<string, string> = {}) =>
  renderServer(<>{await appSettings(project, "backups", search)}<Toaster /></>)
const rows = (table = "What is backed up") =>
  within(screen.getByRole("table", { name: table })).getAllByRole("row").slice(1)
    .map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent))
const plan = "/backups/plan?environment_id=harbor-cafe%3Aproduction"

it("shows the schedule, and leads from each app to its own backups", async () => {
  await open("harbor-cafe")
  expect(screen.getByLabelText("Back up every day at")).toHaveValue("03:00")
  expect(screen.getByLabelText("Keep on this server")).toHaveValue(3)
  expect(screen.getByLabelText("Keep off the server")).toHaveValue(30)
  const when = expect.stringMatching(/^\d+ \w+, \d\d:\d\d$/)
  expect(rows("Apps and their backups")).toEqual([["web", when, "Here: Yes", "Off the server: Yes"]])
  expect(screen.getByRole("link", { name: "web" })).toHaveAttribute("href", "/projects/harbor-cafe/apps/web/settings/backups")
  expect(screen.queryByRole("region", { name: "All backups" })).not.toBeInTheDocument()
  cleanup()
  await open("atlas-docs")
  expect(rows("Apps and their backups")).toEqual([
    ["web", "Nothing to back up", "", ""], ["apiCopied as files, may not restore", when, "Here: Yes", "Off the server: Yes"],
  ])
})

it("sums up an app by what went worst", async () => {
  const at = "2026-12-20T03:00:00Z"
  Object.assign(stage.store.backups.made[1], { created_at: at, here: false })
  await open("harbor-cafe")
  expect(rows("Apps and their backups")[0].slice(1)).toEqual(["20 Dec, 03:00", "Here: No", "Off the server: Yes"])
  cleanup()
  Object.assign(stage.store.backups.made[1], { status: "error", away: false, away_status: "error" })
  await open("harbor-cafe")
  expect(rows("Apps and their backups")[0].slice(1)).toEqual(["Failed on 20 Dec, 03:00", "Here: No", "Off the server: No"])
  cleanup()
  stage.store.backups.made = stage.store.backups.made.filter((b) => b.id !== "bk-visits-2" && b.id !== "bk-visits-1")
  await open("harbor-cafe")
  expect(rows("Apps and their backups")[0][1]).toBe("Not backed up yet")
})

it("shows on an app's page only what that app has", async () => {
  await openApp("harbor-cafe")
  expect(screen.getByText(/^Every day at 03:00 UTC, kept 3 days on this server and 30 days off it\./)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Change the schedule" })).toHaveAttribute("href", "/projects/harbor-cafe/settings/backups")
  expect(rows()).toEqual([
    ["visits (PostgreSQL)", expect.stringMatching(/^\d+ \w+, \d\d:\d\d$/), "Here: Yes", "Off the server: Yes"],
    ["app files, /app/uploads", expect.stringMatching(/^\d+ \w+, \d\d:\d\d$/), "Here: Yes", "Off the server: Yes"],
  ])
  expect(server).toHaveBeenCalledWith("/backups/history?environment_id=harbor-cafe%3Aproduction&app=web")
  cleanup()
  await openApp("atlas-docs")
  expect(screen.getByText("web keeps no files or database of its own, so there is nothing to back up.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Back up now" })).not.toBeInTheDocument()
  cleanup()
  await openApp("atlas-docs", { app: "api" })
  expect(rows()).toHaveLength(1)
  expect(within(screen.getByRole("region", { name: "All backups" })).getAllByRole("listitem")).toHaveLength(1)
})

it("says when a copy failed, when one looks wrong and when files may not restore", async () => {
  await openApp("field-notes")
  expect(rows()[0][3]).toBe("Off the server: Failed, trying again")
  expect(screen.getByText("Check this: it is much smaller than the one before.")).toBeInTheDocument()
  expect(screen.getByText("The copy off the server failed: The storage didn't answer.")).toBeInTheDocument()
  cleanup()
  await openApp("atlas-docs", { app: "api" })
  expect(screen.getByText("Copied as files, may not restore")).toBeInTheDocument()
})

it("says when there was no room on the server", async () => {
  Object.assign(stage.store.backups.made[0], { here: false, note: "No copy on this server: not enough space" })
  await openApp("harbor-cafe")
  expect(rows()[1][0]).toContain("No copy on this server: not enough space")
  expect(rows()[1][2]).toBe("Here: No")
})

it("saves the schedule and which app stands still, off at first", async () => {
  await open("harbor-cafe")
  const pause = screen.getByRole("switch", { name: "Pause web while its files are copied" })
  expect(pause).not.toBeChecked()
  const save = screen.getByRole("button", { name: "Save changes" })
  expect(save).toBeDisabled()
  await userEvent.click(pause)
  const here = screen.getByLabelText("Keep on this server")
  await userEvent.clear(here)
  await userEvent.type(here, "9")
  await userEvent.click(save)
  expect(screen.getByRole("alert")).toHaveTextContent("Keep backups on this server for 1 to 7 days.")
  expect(client).not.toHaveBeenCalled()
  await userEvent.clear(here)
  await userEvent.type(here, "5")
  await userEvent.click(save)
  expect(await screen.findByText("Changes saved")).toBeInTheDocument()
  expect(client.mock.calls).toEqual([
    [plan, { method: "PUT", body: { time: "03:00", days_here: 5, days_away: 30, paused_apps: ["web"] } }],
  ])
  expect(save).toBeDisabled()
})

it("backs up now", async () => {
  await openApp("harbor-cafe")
  expect(screen.getByText("It copies every app of this environment.")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Back up now" }))
  expect(await screen.findByText("The backup has started.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/backups?environment_id=harbor-cafe%3Aproduction", { method: "POST", body: {} })
  expect(router.refresh).toHaveBeenCalled()
})

it("restores only after the app's name was typed, and says what happens", async () => {
  await openApp("harbor-cafe")
  const list = within(screen.getByRole("region", { name: "All backups" }))
  await userEvent.click(list.getAllByRole("button", { name: /^Restore app files/ })[0])
  const question = within(screen.getByRole("alertdialog"))
  expect(question.getByText("web is offline meanwhile. What it has now is backed up first, so you can go back.")).toBeInTheDocument()
  const restore = question.getByRole("button", { name: "Restore" })
  expect(restore).toBeDisabled()
  await userEvent.type(question.getByLabelText("Type web to confirm"), "web")
  await userEvent.click(restore)
  expect(await screen.findByText("Restoring web. It is offline until that is done.")).toBeInTheDocument()
  expect(client).toHaveBeenCalledWith("/backups/bk-menu-2/restore", { method: "POST", body: { confirm: "web" } })
})

it("shows how a restore ended", async () => {
  Object.assign(stage.store.backups.made[0], { restore_status: "error", restore_error: "The restore failed. web is as it was." })
  Object.assign(stage.store.backups.made[1], { restore_status: "ok", restored_at: "2026-12-24T09:00:00Z" })
  await openApp("harbor-cafe")
  expect(screen.getByText("The restore failed. web is as it was.")).toBeInTheDocument()
  expect(screen.getByText("Restored on 24 Dec, 09:00")).toBeInTheDocument()
})

it("lets members only look", async () => {
  stage.role = "member"
  await open("harbor-cafe")
  expect(screen.getByText("Every day at 03:00 UTC, kept 3 days on this server and 30 days off it.")).toBeInTheDocument()
  expect(rows("Apps and their backups")).toHaveLength(1)
  await openApp("harbor-cafe")
  expect(rows()).toHaveLength(2)
  expect(screen.queryByRole("link", { name: "Change the schedule" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Restore|Back up|Save/ })).not.toBeInTheDocument()
})

it("says who can set backups up", async () => {
  forgetBackups(stage.store)
  await open("harbor-cafe")
  expect(screen.getByText("Backups aren't set up yet. Ask the platform's admin.")).toBeInTheDocument()
  cleanup()
  stage.role = "platform_admin"
  await open("harbor-cafe")
  expect(screen.getByRole("link", { name: "Set them up in Platform admin" })).toHaveAttribute("href", "/admin/backups")
})

it("says when nothing is kept off the server, and when there is nothing to back up", async () => {
  Object.assign(stage.store.backups.storage, { connected: false })
  await open("old-journal")
  expect(screen.getByText(/so the copies are only on this server/)).toBeInTheDocument()
  expect(screen.getByText(/there is nothing to back up/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Back up now" })).not.toBeInTheDocument()
})
