import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/errors"
import { openAdmin, setStage, stage } from "@/test/admin"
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

it("lists accounts with the waiting ones first", async () => {
  await openAdmin("accounts")
  const rows = within(screen.getByRole("table", { name: "Accounts" })).getAllByRole("row").slice(1)
  expect(rows.map((row) => within(row).getAllByRole("link")[0].textContent)).toEqual([
    "Field Notes", "Paper Kite", "Harbor Cafe", "Northlight Studio", "Old Mill", "Tin Drum",
  ])
  expect(within(rows[0]).getByText("Waiting")).toBeInTheDocument()
  expect(within(rows[1]).getByText("No plan")).toBeInTheDocument()
})

it("lists them all, however many there are", async () => {
  const [one] = stage.store.platform.teams
  stage.store.platform.teams = Array.from({ length: 501 }, (_, i) => ({ ...one, id: `t-${i}`, slug: `team-${i}`, name: `Team ${i}` }))
  await openAdmin("accounts")
  expect(screen.getByText("Team 500")).toBeInTheDocument()
}, 20_000)

it("offers only the steps the backend allows", async () => {
  await openAdmin("accounts")
  const buttons = within(screen.getByRole("table", { name: "Accounts" })).getAllByRole("button")
    .filter((b) => !b.getAttribute("aria-label")?.startsWith("Change plan"))
  expect(buttons.map((b) => b.getAttribute("aria-label"))).toEqual([
    "Approve Field Notes", "Reject Field Notes", "Approve Paper Kite", "Reject Paper Kite",
    "Suspend Harbor Cafe", "Suspend Northlight Studio", "Reactivate Old Mill",
  ])
})

it("approves at once, and asks before suspending", async () => {
  await openAdmin("accounts")
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(client).toHaveBeenCalledWith("/tenants/field-notes/approve", { method: "POST" })
  expect(await screen.findByText("Field Notes approved")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()

  await userEvent.click(screen.getByRole("button", { name: "Suspend Harbor Cafe" }))
  expect(client).not.toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", expect.anything())
  const asked = within(screen.getByRole("alertdialog", { name: "Suspend Harbor Cafe?" }))
  expect(asked.getByText("Its people can't use the panel until you reactivate it. Its sites stay online.")).toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Suspend" }))
  expect(client).toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", { method: "POST" })
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument())
})

it("says so when somebody else was faster", async () => {
  await openAdmin("accounts")
  client.mockRejectedValueOnce(new ApiError(409, { detail: "Cannot approve a tenant in status 'active'." }))
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(await screen.findByText("Field Notes was changed by somebody else. The list is up to date now.")).toBeInTheDocument()
  expect(screen.queryByText(/tenant/)).not.toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})

const planButton = (team: string) => screen.queryByRole("button", { name: `Change plan of ${team}` })

it("puts a team on another plan", async () => {
  await openAdmin("accounts")
  await userEvent.click(planButton("Harbor Cafe")!)
  const asked = within(screen.getByRole("alertdialog", { name: "Change plan of Harbor Cafe" }))
  expect(asked.getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Starter: 3 apps, 5 mailboxes", "Pro: 10 apps, 25 mailboxes",
  ])
  const send = asked.getByRole("button", { name: "Change plan" })
  expect(send).toBeDisabled()
  await userEvent.selectOptions(asked.getByLabelText("Plan"), "pro")
  await userEvent.click(send)
  expect(client).toHaveBeenCalledWith("/tenants/harbor-cafe/plan", { method: "PUT", body: { plan_key: "pro", even_if_over: false } })
  expect(await screen.findByText("Harbor Cafe is on Pro now")).toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument())
})

it("asks again when the plan is too small, and forgets that for another plan", async () => {
  stage.store.platform.plans[0].max_apps = 1
  stage.store.platform.plans.push({ ...stage.store.platform.plans[0], id: "p-mini", key: "mini", name: "Mini", is_default: false })
  await openAdmin("accounts")
  await userEvent.click(planButton("Northlight Studio")!)
  const asked = within(screen.getByRole("alertdialog"))
  await userEvent.selectOptions(asked.getByLabelText("Plan"), "starter")
  await userEvent.click(asked.getByRole("button", { name: "Change plan" }))
  expect(await asked.findByRole("alert")).toHaveTextContent(/^Northlight Studio has more than Starter allows: \d+ apps \(1 allowed\)\. It would keep them, but couldn't add more\.$/)

  await userEvent.selectOptions(asked.getByLabelText("Plan"), "mini")
  expect(asked.queryByRole("alert")).not.toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Change plan" }))
  await userEvent.click(await asked.findByRole("button", { name: "Change anyway" }))
  expect(client).toHaveBeenLastCalledWith("/tenants/northlight/plan", { method: "PUT", body: { plan_key: "mini", even_if_over: true } })
  expect(await screen.findByText("Northlight Studio is on Mini now")).toBeInTheDocument()
})

it("keeps the choice open when it fails for another reason", async () => {
  await openAdmin("accounts")
  await userEvent.click(planButton("Harbor Cafe")!)
  const asked = within(screen.getByRole("alertdialog"))
  await userEvent.selectOptions(asked.getByLabelText("Plan"), "pro")
  client.mockRejectedValueOnce(new ApiError(422, { detail: "Pro is archived. Choose another plan." }))
  await userEvent.click(asked.getByRole("button", { name: "Change plan" }))
  expect(await asked.findByRole("alert")).toHaveTextContent("Pro is archived. Choose another plan.")
  expect(asked.getByRole("button", { name: "Change plan" })).toBeEnabled()
})

it("lets a team off an archived plan, and a waiting one get its first", async () => {
  stage.store.platform.teams[1].plan_key = "legacy"
  await openAdmin("accounts")
  await userEvent.click(planButton("Harbor Cafe")!)
  expect(screen.getByLabelText("Plan")).toHaveDisplayValue("Choose a plan")
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }))
  expect(planButton("Paper Kite")).toBeInTheDocument()
  expect(planButton("Tin Drum")).not.toBeInTheDocument()
})

it("still shows the accounts when plans can't be had", async () => {
  stage.refused = "/plans"
  await openAdmin("accounts")
  expect(screen.getByRole("button", { name: "Suspend Harbor Cafe" })).toBeInTheDocument()
  expect(planButton("Harbor Cafe")).not.toBeInTheDocument()
})

it("says how accounts get here when there are none", async () => {
  stage.store.platform.teams = []
  await openAdmin("accounts")
  expect(screen.getByText("No accounts yet")).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "New account" })).toBeInTheDocument()
})

const rowOf = (name: string) =>
  within(within(screen.getByRole("table", { name: "Accounts" })).getAllByRole("row").find((row) => within(row).queryByRole("link", { name }))!)

it("says who owns each, who is in it and when somebody was there last", async () => {
  await openAdmin("accounts")
  const cafe = rowOf("Harbor Cafe")
  expect(cafe.getByRole("link", { name: "Harbor Cafe" })).toHaveAttribute("href", "/admin/accounts/harbor-cafe")
  expect(cafe.getByText("Ana Marin")).toBeInTheDocument()
  expect(cafe.getByText("ana@harborcafe.example")).toBeInTheDocument()
  expect(cafe.getByText("2 people, 1 project")).toBeInTheDocument()
  expect(cafe.getByText(/^Last sign-in \d+ \w+$/)).toBeInTheDocument()
  const kite = rowOf("Paper Kite")
  expect(kite.getByText("No owner yet")).toBeInTheDocument()
  expect(kite.getByText("Nobody signed in yet")).toBeInTheDocument()
})

it("finds an account by its name or its owner", async () => {
  await openAdmin("accounts")
  const search = screen.getByRole("searchbox", { name: "Search accounts" })
  const shown = () => within(screen.getByRole("table", { name: "Accounts" })).getAllByRole("row").slice(1).length
  await userEvent.type(search, "ANA@")
  expect(shown()).toBe(1)
  expect(screen.getByRole("link", { name: "Harbor Cafe" })).toBeInTheDocument()
  await userEvent.clear(search)
  await userEvent.type(search, "old-mill")
  expect(shown()).toBe(1)
  await userEvent.clear(search)
  await userEvent.type(search, "xyz")
  expect(screen.getByText("No account fits “xyz”.")).toBeInTheDocument()
})

async function fillNew(name: string, email: string) {
  await userEvent.click(screen.getByRole("button", { name: "New account" }))
  const asked = within(screen.getByRole("alertdialog", { name: "New account" }))
  await userEvent.type(asked.getByLabelText("Name"), name)
  await userEvent.type(asked.getByLabelText("Owner's email"), email)
  return asked
}

it("makes an account and shows the link for its owner once", async () => {
  await openAdmin("accounts")
  const asked = await fillNew("Blue Door", "ida@blue.example")
  await userEvent.selectOptions(asked.getByLabelText("Plan"), "pro")
  await userEvent.click(asked.getByRole("button", { name: "Make account" }))
  expect(client).toHaveBeenCalledWith("/admin/accounts", {
    method: "POST", body: { name: "Blue Door", owner_email: "ida@blue.example", plan_key: "pro" },
  })
  const link = within(await screen.findByRole("alertdialog", { name: "An invitation is on its way to ida@blue.example" }))
  expect(link.getByText(/^http:\/\/localhost(:\d+)?\/auth\/accept-invite\?token=/)).toBeInTheDocument()
  expect(link.getByText("You can also send this link yourself. It works once, for 14 days, and isn't shown again. If it's lost, make a new one on the account's page.")).toBeInTheDocument()
  await userEvent.click(link.getByRole("button", { name: "Done" }))
  expect(router.refresh).toHaveBeenCalled()
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
})

it("keeps what was typed when it is refused, and Enter sends it again", async () => {
  await openAdmin("accounts")
  const asked = await fillNew("Blue Door", "ana@harborcafe.example")
  await userEvent.click(asked.getByRole("button", { name: "Make account" }))
  expect(await asked.findByRole("alert")).toHaveTextContent("That email already belongs to somebody in another account.")
  expect(asked.getByLabelText("Name")).toHaveValue("Blue Door")
  await userEvent.clear(asked.getByLabelText("Owner's email"))
  await userEvent.type(asked.getByLabelText("Owner's email"), "ida@blue.example{Enter}")
  expect(await screen.findByRole("alertdialog", { name: "An invitation is on its way to ida@blue.example" })).toBeInTheDocument()
})

it("makes accounts without plans too", async () => {
  stage.refused = "/plans"
  await openAdmin("accounts")
  const asked = await fillNew("Blue Door", "ida@blue.example")
  expect(asked.queryByLabelText("Plan")).not.toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Make account" }))
  expect(client).toHaveBeenCalledWith("/admin/accounts", {
    method: "POST", body: { name: "Blue Door", owner_email: "ida@blue.example", plan_key: "" },
  })
})

it("leaves the list of parts to the menu on the left", async () => {
  await openAdmin("accounts")
  expect(screen.getByRole("heading", { level: 1, name: "Platform admin" })).toBeInTheDocument()
  expect(screen.queryByRole("navigation", { name: "Platform admin" })).not.toBeInTheDocument()
})

it("doesn't miss an owner in the panel's own account", async () => {
  stage.store.platform.own = "northlight"
  stage.store.team.members.forEach((m) => { m.role = "platform_admin" })
  await openAdmin("accounts")
  const own = within(screen.getByText("This panel").closest("[role=row]") as HTMLElement)
  expect(own.getByText("Platform admins")).toBeInTheDocument()
  expect(own.queryByText("No owner yet")).not.toBeInTheDocument()
})

it("doesn't offer to suspend the panel's own account", async () => {
  stage.store.platform.teams[0].name = "The panel"
  stage.store.platform.own = "northlight"
  await openAdmin("accounts")
  expect(rowOf("The panel").getByText("This panel")).toBeInTheDocument()
  expect(rowOf("The panel").queryByRole("button")).not.toBeInTheDocument()
})

it("is for platform admins only", async () => {
  stage.role = "owner"
  await openAdmin("accounts")
  expect(screen.getByText("Only platform admins can open this page.")).toBeInTheDocument()
  expect(server.mock.calls.filter(([path]) => path.startsWith("/admin/accounts"))).toEqual([])
})
