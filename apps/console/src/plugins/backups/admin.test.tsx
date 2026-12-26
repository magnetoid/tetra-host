import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { formatDayTime } from "@/lib/format"
import { forgetBackups } from "@/sample/backups"
import { openAdmin, setStage, stage } from "@/test/admin"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

it("sets up the key first: shown once with the warning, then typed again", async () => {
  forgetBackups(stage.store)
  await openAdmin("backups")
  expect(screen.getByText("Confirm the recovery key first.")).toBeInTheDocument()
  expect(screen.queryByLabelText("Type the key you wrote down")).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Make the recovery key" }))
  const shown = within(await screen.findByRole("alertdialog", { name: "Your recovery key" }))
  expect(shown.getByText("SAMP-LEKE-YDON-TUSE")).toBeInTheDocument()
  expect(shown.getByText("If the server and the recovery key are both lost, the backups can't be opened by anybody.")).toBeInTheDocument()
  await userEvent.click(shown.getByRole("button", { name: "Done" }))
  expect(screen.queryByText("SAMP-LEKE-YDON-TUSE")).not.toBeInTheDocument()

  const again = screen.getByLabelText("Type the key you wrote down")
  await userEvent.type(again, "nope")
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("That isn't the recovery key.")
  await userEvent.clear(again)
  await userEvent.type(again, "SAMP-LEKE-YDON-TUSE")
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }))
  expect(await screen.findByText("Recovery key confirmed. Backups start tonight.")).toBeInTheDocument()
})

it("connects the storage, keeps what was typed when refused and clears the key after", async () => {
  Object.assign(stage.store.backups.storage, { connected: false, bucket: "" })
  await openAdmin("backups")
  const connect = screen.getByRole("button", { name: "Connect" })
  expect(connect).toBeDisabled()
  await userEvent.type(screen.getByLabelText("Bucket"), "my-backups")
  await userEvent.type(screen.getByLabelText("Key ID"), "005")
  const secret = screen.getByLabelText("Application key")
  expect(secret).toHaveAttribute("type", "password")
  await userEvent.type(secret, "wrong")
  await userEvent.click(connect)
  expect(await screen.findByRole("alert")).toHaveTextContent("Backblaze refused this key.")
  await userEvent.clear(secret)
  await userEvent.type(secret, "right")
  await userEvent.click(connect)
  expect(await screen.findByText("Storage connected and protected.")).toBeInTheDocument()
  expect(client).toHaveBeenLastCalledWith("/admin/backups/storage", {
    method: "PUT", body: { bucket: "my-backups", key_id: "005", secret: "right", leave_old: false },
  })
  await userEvent.click(screen.getByRole("button", { name: "Change the key" }))
  expect(screen.getByLabelText("Application key")).toHaveValue("")
})

it("asks before another bucket leaves the old backups behind", async () => {
  await openAdmin("backups")
  await userEvent.click(screen.getByRole("button", { name: "Change the key" }))
  await userEvent.clear(screen.getByLabelText("Bucket"))
  await userEvent.type(screen.getByLabelText("Bucket"), "new-backups")
  await userEvent.type(screen.getByLabelText("Key ID"), "005")
  await userEvent.type(screen.getByLabelText("Application key"), "right")
  await userEvent.click(screen.getByRole("button", { name: "Connect" }))
  const question = screen.getByRole("alertdialog", { name: "Change the bucket?" })
  expect(question).toHaveTextContent("Backups that are only in northlight-backups can't be restored from the panel any more.")
  expect(client).not.toHaveBeenCalledWith("/admin/backups/storage", expect.anything())
  await userEvent.click(within(question).getByRole("button", { name: "Change the bucket" }))
  expect(client).toHaveBeenLastCalledWith("/admin/backups/storage", {
    method: "PUT", body: { bucket: "new-backups", key_id: "005", secret: "right", leave_old: true },
  })
})

it("says whether the storage is protected, or why not", async () => {
  await openAdmin("backups")
  expect(screen.getByText("Protected for 30 days")).toBeInTheDocument()
  cleanup()
  Object.assign(stage.store.backups.storage, { protected: false, problem: "This key may delete files." })
  await openAdmin("backups")
  expect(screen.getByText("Not protected")).toBeInTheDocument()
  expect(screen.getByText("This key may delete files.")).toBeInTheDocument()
})

it("lists teams with failures first, and the space they use", async () => {
  await openAdmin("backups")
  const rows = within(screen.getByRole("table", { name: "Teams' backups" })).getAllByRole("row").slice(1)
  expect(rows.map((r) => within(r).getAllByRole("cell").map((c) => c.textContent))).toEqual([
    ["Old Mill", expect.any(String), "1 failed", "Here: 1.2 GB", "Off the server: 1.4 GB"],
    ["Northlight Studio", expect.any(String), "1 not copied off the server", "Here: 2.1 GB", "Off the server: 3.4 GB"],
  ])
  expect(screen.getByText("72.0 GB is free on this server.")).toBeInTheDocument()
})

it("backs up the panel itself", async () => {
  await openAdmin("backups")
  const panel = within(screen.getByRole("region", { name: "The panel itself" }))
  expect(panel.getByText("On this server: Yes. Off the server: Yes.")).toBeInTheDocument()
  await userEvent.click(panel.getByRole("button", { name: "Back up now" }))
  expect(client).toHaveBeenCalledWith("/admin/backups/panel", { method: "POST" })
  expect(await screen.findByText("The backup of the panel has started.")).toBeInTheDocument()
})

it("says what is not protected, at the top", async () => {
  forgetBackups(stage.store)
  await openAdmin("backups")
  expect(screen.getByText("Nothing is protected yet: no app, no mail and not the panel.")).toBeInTheDocument()
  cleanup()
  setStage(client, server)
  Object.assign(stage.store.backups.storage, { connected: false, bucket: "" })
  await openAdmin("backups")
  expect(screen.getByText("Everything is lost together with this server until a storage is connected.")).toBeInTheDocument()
  cleanup()
  setStage(client, server)
  await openAdmin("backups")
  expect(screen.queryByText(/Nothing is protected yet|Everything is lost together/)).not.toBeInTheDocument()
})

it("backs up the mail server, now and as often as was chosen", async () => {
  await openAdmin("backups")
  const mail = within(screen.getByRole("region", { name: "The mail server" }))
  expect(mail.getByText("4 messages came or were moved meanwhile. They are in the next backup.")).toBeInTheDocument()
  expect(mail.getByRole("combobox", { name: "How often mail is backed up" })).toHaveDisplayValue("Every 6 hours")
  await userEvent.selectOptions(mail.getByRole("combobox"), "Once a day")
  expect(client).toHaveBeenCalledWith("/admin/backups/mail", { method: "PUT", body: { every_hours: 24 } })
  await userEvent.click(mail.getByRole("button", { name: "Back up now" }))
  expect(client).toHaveBeenCalledWith("/admin/backups/mail", { method: "POST", body: undefined })
  expect(await screen.findByText("The backup of the mail server has started.")).toBeInTheDocument()
})

it("says when the last good backup of mail was, after one that failed", async () => {
  const [last, good] = stage.store.backups.mail.made
  Object.assign(last, { status: "error", error: "The disk is full." })
  await openAdmin("backups")
  expect(screen.getByText(`The last good one is from ${formatDayTime(good.created_at)}.`)).toBeInTheDocument()
  cleanup()
  stage.store.backups.mail.made = [last]
  await openAdmin("backups")
  expect(screen.getByText("None of the last ones was good.")).toBeInTheDocument()
})

it("says when the mail server isn't here, or can't be backed up", async () => {
  const mail = { found: false as boolean | null, problem: "", every_hours: 6, backups: [] }
  stage.answer = (path, body) => (path === "/admin/backups" ? { ...(body as object), mail } : body)
  await openAdmin("backups")
  const card = () => within(screen.getByRole("region", { name: "The mail server" }))
  expect(card().getByText("Mailcow isn't on this server, so the panel doesn't back up its mail.")).toBeInTheDocument()
  expect(card().queryByRole("button")).not.toBeInTheDocument()
  cleanup()
  Object.assign(mail, { found: null, problem: "The server didn't answer, so it isn't known whether Mailcow is here." })
  await openAdmin("backups")
  expect(card().getByText("Not backed up yet")).toBeInTheDocument()
  expect(card().getByRole("status")).toHaveTextContent("it isn't known whether Mailcow is here")
})
