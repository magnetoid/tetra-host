import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { openAdmin, setStage, stage } from "@/test/admin"

import { PlatformOverviewScreen } from "./overview-screen"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

const part = (name: string) => screen.getByRole("region", { name })
const number = (region: string, term: string) => within(part(region)).getByText(term).closest("div")?.querySelector("dd")?.textContent

it("shows who is waiting, what works and what is connected", async () => {
  await openAdmin("overview")
  const waiting = within(part("Waiting for approval"))
  expect(waiting.getAllByRole("listitem")).toHaveLength(2)
  // Anybody can sign up under another team's name.
  expect(waiting.getByText("Paper Kite").closest("li")).toHaveTextContent("paper-kite")
  await userEvent.click(waiting.getByRole("button", { name: "Approve Paper Kite" }))
  expect(client).toHaveBeenCalledWith("/tenants/paper-kite/approve", { method: "POST" })
  expect(within(part("Health")).getByText("AI gateway").closest("li")).toHaveTextContent("Slow or failing")
  expect(within(part("Providers")).getByText("Cloudflare").closest("li")).toHaveTextContent("Not set up")
})

it("counts accounts, what they have and what they were promised", async () => {
  await openAdmin("overview")
  expect(["Active", "Waiting", "Suspended", "Rejected"].map((t) => number("Accounts", t))).toEqual(["2", "2", "1", "1"])
  expect(within(part("Accounts")).getByRole("link", { name: "All accounts" })).toHaveAttribute("href", "/admin/accounts")
  expect(["People", "Apps", "Databases", "Plans"].map((t) => number("In total", t))).toEqual(["9", "14", "4", "2"])
  expect(["vCPU", "Memory", "Disk"].map((t) => number("Promised to accounts", t))).toEqual(["9", "18 GB", "90 GB"])
})

it("shows the five latest changes", async () => {
  await openAdmin("overview")
  const rows = within(part("Latest changes")).getAllByRole("listitem")
  expect(rows).toHaveLength(5)
  expect(rows[0]).toHaveTextContent("sam@northlight.example · tenant.approve · harbor-cafe")
  expect(within(part("Latest changes")).getByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/admin/audit-log")
})

it("leaves out money parts that are all zero", async () => {
  await openAdmin("overview")
  expect(number("AI", "Credit held for accounts")).toBe("$45.60")
  expect(screen.queryByRole("region", { name: "Sales" })).not.toBeInTheDocument()
})

it("has no waiting part when nobody waits", async () => {
  stage.store.platform.teams = stage.store.platform.teams.filter((t) => t.status !== "pending")
  await openAdmin("overview")
  expect(screen.queryByRole("region", { name: "Waiting for approval" })).not.toBeInTheDocument()
})

it.each([
  ["/status", "Health couldn't be loaded.", "Providers"],
  ["/admin", "Providers couldn't be loaded.", "Health"],
])("still shows the rest when %s fails", async (path, sentence, other) => {
  vi.spyOn(console, "error").mockImplementation(() => {})
  const answer = server.getMockImplementation()!
  server.mockImplementation((asked: string, init?: object) => (asked === path ? Promise.reject(new Error("Down")) : answer(asked, init)))
  await openAdmin("overview")
  expect(screen.getByText(sentence)).toBeInTheDocument()
  expect(within(part(other)).getAllByRole("listitem").length).toBeGreaterThan(0)
  expect(part("Latest changes")).toBeInTheDocument()
})

it.each(["/status", "/admin"])("doesn't wait for %s, which asks other servers", async (path) => {
  const answer = server.getMockImplementation()!
  server.mockImplementation((asked: string, init?: object) => (asked === path ? new Promise(() => {}) : answer(asked, init)))
  expect(await PlatformOverviewScreen()).toBeTruthy()
})

it("lists platform admins only", async () => {
  await openAdmin("admins")
  const people = within(screen.getByRole("list", { name: "Platform admins" })).getAllByRole("listitem")
  expect(people.map((li) => li.querySelector("p")?.textContent)).toEqual(["Sam Reed (you)"])
  expect(screen.getByText("People who can open Platform admin. They are set up on the server, not here.")).toBeInTheDocument()
})
