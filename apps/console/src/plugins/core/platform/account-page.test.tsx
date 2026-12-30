import { cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { formatDay } from "@/lib/format"
import { openAccount, setStage, stage } from "@/test/admin"
import { router } from "@/test/navigation"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

const part = (name: string) => within(screen.getByRole("region", { name }))
const number = (term: string) => part("Use").getByText(term).nextElementSibling?.textContent
const personRow = (name: string) =>
  within(within(screen.getByRole("table", { name: "People" })).getAllByRole("row").find((row) => within(row).queryByText(name))!)
const asked = (name: string) => within(screen.getByRole("alertdialog", { name }))

it("shows whose account it is, and what it uses", async () => {
  await openAccount("harbor-cafe")
  expect(screen.getByRole("heading", { level: 2, name: "Harbor Cafe" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "All accounts" })).toHaveAttribute("href", "/admin/accounts")
  expect(screen.getByText("Active")).toBeInTheDocument()
  expect(part("Owner").getByText("Ana Marin")).toBeInTheDocument()
  expect(part("Owner").getByText("ana@harborcafe.example")).toBeInTheDocument()
  expect(part("Owner").getByText(/^Last sign-in \d+ \w+$/)).toBeInTheDocument()
  expect(part("Use").getByText("Plan: Starter")).toBeInTheDocument()
  expect(["Apps", "Domains", "Mailboxes"].map(number)).toEqual(["1 of 3", "1 of 5", "0 of 5"])
  expect(screen.getByRole("button", { name: "Change plan of Harbor Cafe" })).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Suspend Harbor Cafe" })).toBeInTheDocument()
  expect(screen.queryByText("Open this account")).not.toBeInTheDocument()
})

it("says what isn't known and what has no limit", async () => {
  stage.answer = (path, body) => path === "/admin/accounts/harbor-cafe"
    ? { ...(body as object), use: { apps: 3, apps_limit: null, domains: 2, domains_limit: 10, mailboxes: null, mailboxes_limit: 20 } }
    : body
  await openAccount("harbor-cafe")
  expect(["Apps", "Domains", "Mailboxes"].map(number)).toEqual(["3", "2 of 10", "Unknown"])
})

it("shows what it really used, and leaves that out where Usage is off", async () => {
  await openAccount("harbor-cafe")
  const used = part("Used in the last 30 days")
  expect(within(used.getByRole("list", { name: "Used" })).getAllByRole("listitem")).toHaveLength(5)
  expect(used.getByRole("list", { name: "Services of Website" })).toHaveTextContent("site")
  expect(used.getByRole("heading", { name: "By project", level: 4 })).toBeInTheDocument()
  cleanup()
  stage.refused = "/admin/usage"
  vi.spyOn(console, "error").mockImplementation(() => {})
  await openAccount("harbor-cafe")
  expect(screen.queryByRole("region", { name: "Used in the last 30 days" })).not.toBeInTheDocument()
  expect(part("Use").getByText("Plan: Starter")).toBeInTheDocument()
})

it("lists its people with their second step, and its projects with how they are", async () => {
  await openAccount("harbor-cafe")
  expect(personRow("Ana Marin").getByText("Second step on")).toBeInTheDocument()
  expect(personRow("Max Cole").getByText("Second step off")).toBeInTheDocument()
  const projects = part("Projects")
  expect(projects.getByText("Website")).toBeInTheDocument()
  expect(projects.getByText("harborcafe.example")).toBeInTheDocument()
  expect(projects.getByText("Live")).toBeInTheDocument()
  expect(projects.getByText(/^site: build failed \d+ \w+, \d\d:\d\d\. The version from \d+ \w+ still runs$/)).toBeInTheDocument()
  expect(projects.queryByRole("link")).not.toBeInTheDocument()
})

it("makes a link for the owner of an account that has none", async () => {
  stage.store.platform.accounts.invites = {}
  await openAccount("paper-kite")
  expect(part("Owner").getByText("No owner yet")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Make a link for its owner" }))
  const form = asked("Make a link for the owner of Paper Kite")
  await userEvent.type(form.getByLabelText("Owner's email"), "ana@harborcafe.example")
  await userEvent.click(form.getByRole("button", { name: "Make link" }))
  expect(await form.findByRole("alert")).toHaveTextContent("That email already belongs to somebody in another account.")
  await userEvent.clear(form.getByLabelText("Owner's email"))
  await userEvent.type(form.getByLabelText("Owner's email"), "noa@paperkite.example{Enter}")
  expect(client).toHaveBeenLastCalledWith("/admin/accounts/paper-kite/owner-link", { method: "POST", body: { email: "noa@paperkite.example" } })
  const link = within(await screen.findByRole("alertdialog", { name: "An invitation is on its way to noa@paperkite.example" }))
  expect(link.getByText(/^http:\/\/localhost(:\d+)?\/auth\/accept-invite\?token=/)).toBeInTheDocument()
  await userEvent.click(link.getByRole("button", { name: "Done" }))
  expect(router.refresh).toHaveBeenCalled()
})

it("says to send the owner's link when the panel didn't mail it", async () => {
  stage.store.platform.accounts.invites = {}
  stage.store.panelMail.setup.ready = false
  await openAccount("paper-kite")
  await userEvent.click(screen.getByRole("button", { name: "Make a link for its owner" }))
  await userEvent.type(asked("Make a link for the owner of Paper Kite").getByLabelText("Owner's email"), "noa@paperkite.example{Enter}")
  expect(await screen.findByRole("alertdialog", { name: "Send this link to noa@paperkite.example" })).toBeInTheDocument()
})

it("asks before a new link ends the old one", async () => {
  const [invite] = stage.store.platform.accounts.invites["paper-kite"]
  await openAccount("paper-kite")
  expect(part("Owner").getByText("No owner yet")).toBeInTheDocument()
  expect(part("Owner").getByText(`noa@paperkite.example hasn't used the link yet. It works until ${formatDay(invite.expires_at)}.`)).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Make a new link for noa@paperkite.example" }))
  expect(client).not.toHaveBeenCalled()
  const question = asked("Make a new link for noa@paperkite.example?")
  expect(question.getByText("The old link stops working.")).toBeInTheDocument()
  await userEvent.click(question.getByRole("button", { name: "Make a new link" }))
  expect(await screen.findByRole("alertdialog", { name: "An invitation is on its way to noa@paperkite.example" })).toBeInTheDocument()
})

it("ends a link that went to a wrong address, and makes one for another", async () => {
  await openAccount("paper-kite")
  await userEvent.click(screen.getByRole("button", { name: "Make a link for another email" }))
  const form = asked("Make a link for the owner of Paper Kite")
  await userEvent.type(form.getByLabelText("Owner's email"), "noa@paper-kite.example{Enter}")
  expect(client).toHaveBeenLastCalledWith("/admin/accounts/paper-kite/owner-link", { method: "POST", body: { email: "noa@paper-kite.example" } })
  await userEvent.click(within(await screen.findByRole("alertdialog", { name: /^An invitation is on its way/ })).getByRole("button", { name: "Done" }))
  await userEvent.click(screen.getByRole("button", { name: "Cancel the link for noa@paperkite.example" }))
  expect(client).toHaveBeenLastCalledWith("/admin/accounts/paper-kite/invites/i-noa", { method: "DELETE" })
  expect(await screen.findByText("The link for noa@paperkite.example no longer works.")).toBeInTheDocument()
  expect(stage.store.platform.accounts.invites["paper-kite"].map((i) => i.email)).toEqual(["noa@paper-kite.example"])
})

it("says when a link ran out", async () => {
  const [invite] = stage.store.platform.accounts.invites["paper-kite"]
  invite.expires_at = "2026-01-05T10:00:00Z"
  await openAccount("paper-kite")
  expect(part("Owner").getByText("The link for noa@paperkite.example ran out on 5 Jan.")).toBeInTheDocument()
})

it("offers no link in a rejected account", async () => {
  stage.store.platform.accounts.people["tin-drum"] = []
  await openAccount("tin-drum")
  expect(part("Owner").getByText("No owner yet")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /link/ })).not.toBeInTheDocument()
})

it("asks before making somebody an owner, and keeps the last one", async () => {
  await openAccount("harbor-cafe")
  expect(personRow("Ana Marin").queryByRole("combobox")).not.toBeInTheDocument()
  expect(personRow("Ana Marin").getByText("The only owner. Make somebody else an owner first.")).toBeInTheDocument()
  const role = screen.getByRole("combobox", { name: "Role of Max Cole" })
  await userEvent.selectOptions(role, "owner")
  expect(client).not.toHaveBeenCalled()
  const question = asked("Make Max Cole an owner?")
  expect(question.getByText("Max Cole can then do everything in Harbor Cafe, also remove other owners.")).toBeInTheDocument()
  await userEvent.click(question.getByRole("button", { name: "Cancel" }))
  expect(role).toHaveValue("member")
  await userEvent.selectOptions(role, "owner")
  await userEvent.click(asked("Make Max Cole an owner?").getByRole("button", { name: "Make owner" }))
  expect(client).toHaveBeenCalledWith("/admin/accounts/harbor-cafe/people/p-max/role", { method: "POST", body: { role: "owner" } })
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
})

it("lets one of two owners become something else without asking", async () => {
  stage.store.platform.accounts.people["harbor-cafe"][1].role = "owner"
  await openAccount("harbor-cafe")
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Role of Ana Marin" }), "member")
  expect(client).toHaveBeenCalledWith("/admin/accounts/harbor-cafe/people/p-ana/role", { method: "POST", body: { role: "member" } })
})

it("says so when there is no such account", async () => {
  await openAccount("no-such")
  expect(screen.getByText("There is no account here.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "All accounts" })).toHaveAttribute("href", "/admin/accounts")
})

it("leaves the panel's own account alone", async () => {
  stage.store.platform.own = "northlight"
  await openAccount("northlight")
  expect(screen.getByText("This panel")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /^(Change plan|Suspend)/ })).not.toBeInTheDocument()
  expect(number("Apps")).toMatch(/^\d+$/)
})

it("asks for no owner in the panel's own account", async () => {
  stage.store.platform.own = "northlight"
  stage.store.team.members.forEach((m) => { m.role = m.role === "owner" ? "platform_admin" : "member" })
  await openAccount("northlight")
  expect(part("Owner").getByText("Platform admins look after this account.")).toBeInTheDocument()
  expect(screen.queryByText("No owner yet")).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /link/ })).not.toBeInTheDocument()
  const [role] = screen.getAllByRole("combobox")
  expect(within(role).getAllByRole("option").map((o) => o.textContent)).toEqual(["Admin", "Member"])
})

it("is for platform admins only", async () => {
  stage.role = "owner"
  await openAccount("harbor-cafe")
  expect(screen.getByText("Only platform admins can open this page.")).toBeInTheDocument()
  expect(server.mock.calls.map(([path]) => path)).not.toContainEqual(expect.stringContaining("/admin/accounts"))
})
