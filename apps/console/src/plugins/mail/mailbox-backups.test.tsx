import { act, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, Role } from "@/contract/plugins"
import { formatDayTime } from "@/lib/format"
import { forgetBackups } from "@/sample/backups"
import { setStage, stage } from "@/test/admin"
import { renderServer } from "@/test/render-server"

import { MailTab } from "./mail-tab"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
const who = vi.hoisted(() => ({ person: {} as Partial<Capabilities["person"]> }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))
vi.mock("@/lib/capabilities", async (original) => ({ ...(await original<object>()), getCapabilities: async () => ({ person: who.person }) }))
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const DOMAIN = "northlight.example"
beforeEach(() => setStage(api))
afterEach(() => vi.useRealTimers())

const open = async (role: Role = "owner") => {
  const domain = { name: DOMAIN, zone: null, mail: [{ domain_name: DOMAIN, mailboxes: 3, aliases: 2, active: true }], hostnames: [] }
  who.person = { role, reach: "all", looks_after_mail: false }
  return renderServer(<>{await MailTab({ domain, silent: [], role, searchParams: {} })}<Toaster /></>)
}
const openBackups = async (address: string) => {
  await userEvent.click(within(screen.getByRole("listitem", { name: address })).getByRole("button", { name: `Change ${address}` }))
  await userEvent.click(await screen.findByRole("menuitem", { name: "Backups" }))
  return within(await screen.findByRole("dialog", { name: `Backups of ${address}` }))
}
const madeAt = (i: number) => formatDayTime(stage.store.backups.mail.made[i].created_at)

it("says when mail was last backed up", async () => {
  await open("member")
  expect(screen.getByText(`Last backup ${madeAt(0)}.`)).toBeInTheDocument()
})

it("says when the last backup is old, or only on this server", async () => {
  const [last] = stage.store.backups.mail.made
  Object.assign(last, { away: false, created_at: new Date(Date.now() - 13 * 3_600_000).toISOString() })
  await open("member")
  expect(screen.getByText(/^Last backup .*, only on this server\.$/)).toHaveTextContent(`Last backup ${madeAt(0)}, only on this server. There should be a newer one.`)
})

it("says that nothing is backed up, and only sends a platform admin to set it up", async () => {
  forgetBackups(stage.store)
  const { unmount } = await open()
  expect(screen.getByText("Mail isn't backed up yet.")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Set backups up in Platform admin" })).not.toBeInTheDocument()
  expect(screen.queryByRole("heading", { name: "Deleted mailboxes" })).not.toBeInTheDocument()
  unmount()
  await open("platform_admin")
  expect(screen.getByRole("link", { name: "Set backups up in Platform admin" })).toHaveAttribute("href", "/admin/backups")
  const dialog = await openBackups(`ops@${DOMAIN}`)
  expect(await dialog.findByText("Mail isn't backed up yet.")).toBeInTheDocument()
  expect(dialog.queryByRole("button", { name: "Bring back" })).not.toBeInTheDocument()
})

it("brings mail back from the backup that was chosen, and says how it goes", async () => {
  await open()
  const dialog = await openBackups(`ops@${DOMAIN}`)
  const from = await dialog.findByRole("combobox", { name: "Bring back mail from" })
  expect(within(from).getAllByRole("option").map((o) => o.textContent)).toEqual([0, 1, 2].map((i) => `${madeAt(i)}, 2,210 messages`))
  expect(dialog.getByText(/Nothing that is there now changes\. Calendars and contacts aren't brought back here\./)).toBeInTheDocument()

  vi.useFakeTimers({ shouldAdvanceTime: true })
  await userEvent.selectOptions(from, "bk-mail-1")
  await userEvent.click(dialog.getByRole("button", { name: "Bring back" }))
  expect(await dialog.findByText("Waiting its turn")).toBeInTheDocument()
  expect(api).toHaveBeenCalledWith(`/mail/mailboxes/ops%40${DOMAIN}/restore`, { method: "POST", body: { backup_id: "bk-mail-1" } })
  expect(dialog.getByRole("button", { name: "Bring back" })).toBeDisabled()
  await act(() => vi.advanceTimersByTimeAsync(3000))
  expect(await dialog.findByText(`Bringing back mail from ${madeAt(2)}`)).toBeInTheDocument()
  await act(() => vi.advanceTimersByTimeAsync(3000))
  // When it was is said too: the next time somebody looks may be weeks later.
  expect(await dialog.findByText(/^\d+ \w+, \d\d:\d\d: 2,210 messages are in “Restored \d+ \w+”\.$/)).toBeInTheDocument()
  expect(dialog.getByRole("button", { name: "Bring back" })).toBeEnabled()
})

it("gives the keyboard back to the mailbox when it closes", async () => {
  await open()
  const dialog = await openBackups(`ops@${DOMAIN}`)
  await userEvent.click(dialog.getByRole("button", { name: "Close" }))
  await waitFor(() => expect(screen.getByRole("button", { name: `Change ops@${DOMAIN}` })).toHaveFocus())
})

it("says that it couldn't look, until it can again", async () => {
  await open()
  const dialog = await openBackups(`ops@${DOMAIN}`)
  vi.useFakeTimers({ shouldAdvanceTime: true })
  await userEvent.click(await dialog.findByRole("button", { name: "Bring back" }))
  await dialog.findByText("Waiting its turn")
  stage.refused = "/mail/mailboxes"
  await act(() => vi.advanceTimersByTimeAsync(3000))
  expect(await dialog.findByRole("alert")).toBeInTheDocument()
  stage.refused = ""
  await act(() => vi.advanceTimersByTimeAsync(3000))
  await waitFor(() => expect(dialog.queryByRole("alert")).not.toBeInTheDocument())
})

it("offers to switch on a mailbox that is switched off, as nothing can be brought back to it", async () => {
  stage.store.mail.mailboxes.find((m) => m.username === `ops@${DOMAIN}`)!.active = false
  await open()
  const dialog = await openBackups(`ops@${DOMAIN}`)
  await userEvent.click(await dialog.findByRole("button", { name: "Bring back" }))
  expect(await dialog.findByRole("alert")).toHaveTextContent("This mailbox is switched off. Switch it on first.")
  await userEvent.click(dialog.getByRole("button", { name: "Close" }))
  await userEvent.click(screen.getByRole("button", { name: `Change ops@${DOMAIN}` }))
  await userEvent.click(await screen.findByRole("menuitem", { name: "Switch on" }))
  expect(await screen.findByText(`ops@${DOMAIN} is switched on.`)).toBeInTheDocument()
  expect(api).toHaveBeenCalledWith(`/mail/mailboxes/ops%40${DOMAIN}`, { method: "PATCH", body: { active: true } })
  await userEvent.click(screen.getByRole("button", { name: `Change ops@${DOMAIN}` }))
  expect(await screen.findByRole("menuitem", { name: "Change size" })).toBeInTheDocument()
  expect(screen.queryByRole("menuitem", { name: "Switch on" })).not.toBeInTheDocument()
})

it("says why mail didn't come back, and what was refused", async () => {
  const [last] = stage.store.backups.mail.restores
  Object.assign(last, { status: "error", error: "There isn't enough room in this mailbox." })
  await open()
  const dialog = await openBackups(`press@${DOMAIN}`)
  expect(await dialog.findByRole("status")).toHaveTextContent("There isn't enough room in this mailbox.")
  last.status = "running"
  await userEvent.click(dialog.getByRole("button", { name: "Bring back" }))
  expect(await dialog.findByRole("alert")).toHaveTextContent("Mail is being brought back to this mailbox already.")
})

it("never shows an unknown number of messages as zero", async () => {
  Object.assign(stage.store.backups.mail.restores[0], { messages: null })
  await open()
  const dialog = await openBackups(`press@${DOMAIN}`)
  expect(await dialog.findByRole("status")).toHaveTextContent("the mail is in “Restored 20 Dec”.")
})

it("makes a deleted mailbox again, and shows its password once", async () => {
  await open()
  const gone = `lena@${DOMAIN}`
  const row = within(within(screen.getByRole("list", { name: "Deleted mailboxes" })).getByRole("listitem", { name: gone }))
  await userEvent.click(row.getByRole("button", { name: `Bring back ${gone}` }))
  const dialog = within(await screen.findByRole("dialog", { name: `Bring back ${gone}` }))
  expect(dialog.getByText(/made again with a new password/)).toBeInTheDocument()
  await userEvent.click(await dialog.findByRole("button", { name: "Bring back" }))
  const shown = await screen.findByRole("alertdialog", { name: `The new password of ${gone}` })
  expect(shown).toHaveTextContent(/smpl-\d+-made-once/)
  await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
  // Its mail still comes, and may not: that isn't left unsaid.
  const after = await screen.findByRole("dialog", { name: `Backups of ${gone}` })
  expect(await within(after).findByRole("status")).toHaveTextContent(/Waiting its turn|Bringing back/)
  expect(screen.queryByText(/made-once/)).not.toBeInTheDocument()
  const rowOf = () => within(screen.getByRole("list", { name: "Mailboxes", hidden: true })).getByRole("listitem", { name: gone, hidden: true })
  stage.store.mail.mailboxes.find((m) => m.username === gone)!.messages = 318
  await userEvent.click(within(after).getByRole("button", { name: "Close" }))
  // Its mail came while the password was on the screen, so nobody saw it end.
  await waitFor(() => expect(rowOf()).toHaveTextContent("318 messages"))
  await waitFor(() => expect(screen.queryByRole("heading", { name: "Deleted mailboxes" })).not.toBeInTheDocument())
  expect(screen.queryByText(/made-once/)).not.toBeInTheDocument()
  expect(within(screen.getByRole("list", { name: "Mailboxes" })).getByRole("listitem", { name: gone })).toBeInTheDocument()
})

it("says when a mailbox came back smaller than it was", async () => {
  const gone = `lena@${DOMAIN}`
  stage.store.backups.mail.made.forEach((b) => b.held.forEach((h) => { if (h.address === gone) h.quota_bytes = 900 * 1024 ** 3 }))
  await open()
  await userEvent.click(screen.getByRole("button", { name: `Bring back ${gone}` }))
  const dialog = within(await screen.findByRole("dialog", { name: `Bring back ${gone}` }))
  await userEvent.click(await dialog.findByRole("button", { name: "Bring back" }))
  expect(await screen.findByText(/^Its size is .* GB now instead of 900 GB, as your plan has no more left\.$/)).toBeInTheDocument()
})

it("says nothing of an earlier time when a mailbox was deleted since", async () => {
  await open()
  const store = stage.store
  store.backups.mail.restores.unshift({ ...store.backups.mail.restores[0], id: "old", address: `lena@${DOMAIN}` })
  await userEvent.click(screen.getByRole("button", { name: `Bring back lena@${DOMAIN}` }))
  const dialog = within(await screen.findByRole("dialog", { name: `Bring back lena@${DOMAIN}` }))
  await dialog.findByRole("combobox")
  expect(dialog.queryByRole("status")).not.toBeInTheDocument()
})

it("doesn't offer members to bring anything back", async () => {
  await open("member")
  expect(screen.queryByRole("heading", { name: "Deleted mailboxes" })).not.toBeInTheDocument()
})
