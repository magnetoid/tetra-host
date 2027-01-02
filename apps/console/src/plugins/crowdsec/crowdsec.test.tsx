import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { AttackSummary } from "@/contract/attacks"
import type { Capabilities } from "@/contract/plugins"
import { openAdmin, setStage, stage } from "@/test/admin"
import { place, router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { projectNumbers } from "./project-numbers"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
  place.search = ""
})

const open = async (search: Record<string, string> = {}) => {
  place.search = new URLSearchParams(search).toString()
  return renderServer(await MenuPage({ params: Promise.resolve({ menu: "security" }), searchParams: Promise.resolve(search) }))
}
const openTab = async (project: string) =>
  renderServer(await TabPage({ params: Promise.resolve({ project, tab: "security" }), searchParams: Promise.resolve({}) }))
const part = (name: string) => within(screen.getByRole("region", { name }))

it("says who was attacked, how, and that nobody is blocked", async () => {
  await open()
  expect(screen.getByRole("heading", { level: 1, name: "Security" })).toBeInTheDocument()
  expect(screen.getByText("Watching only")).toBeInTheDocument()
  expect(part("Aimed at").getByRole("link", { name: /Harbor Cafe, web/ })).toHaveAttribute("href", "/security?show=attacks&search=harbor-cafe.example")
  expect(part("What they tried").getByRole("link", { name: "Guessing passwords" })).toHaveAttribute("href", "/security?show=attacks&tried=Guessing+passwords")
  expect(screen.getByText(/They are only watched: nobody is blocked/)).toBeInTheDocument()
  expect(part("What they tried").getByText("Tried many passwords on a sign-in page.")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Blocked" })).not.toBeInTheDocument()
})

it("starts with what needs somebody in all projects, with the way there", async () => {
  await open()
  const [first, second] = screen.getAllByRole("heading", { level: 2 })
  expect([first, second].map((h) => h.textContent)).toEqual(["Needs attention", "Attacks on the whole server"])
  const all = part("Needs attention")
  expect(all.getByText("2 things to put right")).toBeInTheDocument()
  expect(all.getByRole("link", { name: "Field Notes" })).toHaveAttribute("href", "/projects/field-notes/security")
  expect(all.getByRole("heading", { name: "Apps share a network with other apps" })).toBeInTheDocument()
  // What counts for the whole team is there once.
  expect(all.getAllByRole("heading", { name: "People who sign in with only a password" })).toHaveLength(1)
})

it("says so when nobody watches any more", async () => {
  stage.store.attacks.stopped = true
  await open()
  expect(screen.getByText("Nobody watches for attacks now")).toBeInTheDocument()
  expect(screen.getByText(/^CrowdSec last answered .* Your apps work as usual\.$/)).toBeInTheDocument()
})

it("offers a platform admin to start, and only tells others", async () => {
  Object.assign(stage.store.attacks, { wanted: false, list: [] })
  const { unmount } = await open()
  expect(screen.getByRole("link", { name: "Start watching" })).toHaveAttribute("href", "/admin/security")
  unmount()
  stage.role = "owner"
  await open()
  expect(screen.getByText("The platform hasn't turned this on yet.")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "Start watching" })).not.toBeInTheDocument()
})

it("gives a member the numbers without a way to addresses", async () => {
  stage.answer = (path, body) => {
    const capabilities = body as Capabilities
    if (path === "/meta/capabilities") Object.assign(capabilities.items, { security_tabs: [] })
    return body
  }
  stage.role = "member"
  await open()
  expect(part("Aimed at").queryByRole("link")).not.toBeInTheDocument()
  expect(screen.queryByRole("navigation", { name: "Security" })).not.toBeInTheDocument()
})

it("shows each attack, narrowed down as the address says", async () => {
  await open({ show: "attacks", tried: "Guessing passwords", period: "30d" })
  const rows = within(screen.getByRole("table", { name: "Attacks" })).getAllByRole("row").slice(1)
  expect(rows.length).toBeGreaterThan(3)
  for (const row of rows) expect(row).toHaveTextContent("Guessing passwords")
  expect(within(rows[0]).getAllByRole("link")[0]).toHaveAttribute(
    "href", expect.stringMatching(/^\/security\?show=attacks&tried=Guessing\+passwords&period=30d&from=/),
  )
})

it("searches with what was chosen before", async () => {
  await open({ show: "attacks", period: "30d", page: "2" })
  await userEvent.type(screen.getByRole("searchbox"), " 203.0.113 {Enter}")
  expect(router.push).toHaveBeenCalledWith("/security?show=attacks&search=203.0.113&period=30d")
})

it("opens one address in a window with what it asked for", async () => {
  await open({ show: "attacks", from: "203.0.113.24" })
  const window_ = within(await screen.findByRole("dialog", { name: "203.0.113.24" }))
  expect(window_.getByText("Netherlands")).toBeInTheDocument()
  expect(window_.getAllByRole("list", { name: "What it asked for" })[0]).toHaveTextContent(/GET|POST/)
  expect(window_.getAllByText("nothing there").length).toBeGreaterThan(0)
  expect(window_.queryByRole("button", { name: /Block/ })).not.toBeInTheDocument()
})

it("says when nothing is known of an address", async () => {
  await open({ show: "attacks", from: "192.0.2.250" })
  expect(await screen.findByText("Nothing was seen from this address.")).toBeInTheDocument()
})

it("tells a project about its own attacks", async () => {
  await openTab("harbor-cafe")
  expect(part("Attacks").getByText(/^\d+ attacks$/)).toBeInTheDocument()
  expect(part("Attacks").getByRole("link", { name: "See them all" })).toHaveAttribute("href", "/security?show=attacks&project=harbor-cafe")
})

it("puts a line only on projects that were attacked", async () => {
  const summary = (await server("/console/security/attacks/summary?period=7d")) as AttackSummary
  const { rows, totals } = projectNumbers.numbers(summary, "7d")
  expect(totals).toEqual([])
  expect(Object.keys(rows).sort()).toEqual(["atlas-docs", "harbor-cafe"])
  expect(rows["harbor-cafe"].phone).toMatch(/^\d+ attacks$/)
})

it("keeps the way to older attacks when nobody watches and the week was quiet", async () => {
  Object.assign(stage.store.attacks, { wanted: false, list: stage.store.attacks.list.filter((a) => Date.now() - a.at.getTime() > 10 * 86_400_000) })
  await open()
  expect(screen.getByRole("link", { name: "30 days" })).toBeInTheDocument()
  expect(screen.getByText("Watching is turned off")).toBeInTheDocument()
})

it("says why it can't start", async () => {
  Object.assign(stage.store.attacks, { since: new Date(), stopped: false })
  stage.answer = (path, body) => (path === "/admin/security" ? { ...(body as object), problem: "Docker says: no space left on device" } : body)
  await openAdmin("security")
  expect(screen.getByText(/no space left on device/)).toBeInTheDocument()
})

it("is stopped only after a question, and started with one click", async () => {
  await openAdmin("security")
  await userEvent.click(screen.getByRole("switch", { name: "Watch for attacks" }))
  expect(client).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole("button", { name: "Stop watching" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(stage.store.attacks.wanted).toBe(false)
})
