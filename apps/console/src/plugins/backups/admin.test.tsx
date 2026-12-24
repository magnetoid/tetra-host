import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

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
