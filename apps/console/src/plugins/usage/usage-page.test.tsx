import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import type { MeasuredUse, Usage } from "@/contract/usage"
import { resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

const open = async (search: Record<string, string> = {}) =>
  renderServer(await MenuPage({ params: Promise.resolve({ menu: "usage" }), searchParams: Promise.resolve(search) }))

/** Changes what one address answers. */
async function answering<T extends object>(start: string, change: (body: T) => object) {
  const server = await import("@/lib/api-server")
  const real = server.api as (path: string, ...rest: unknown[]) => Promise<unknown>
  vi.spyOn(server, "api").mockImplementation(async (path: string, ...rest: unknown[]) => {
    const body = await real(path, ...rest)
    return path.startsWith(start) ? change(body as T) : body
  })
}

const tiles = () => within(screen.getByRole("list", { name: "Used" })).getAllByRole("listitem")
const plan = () => within(screen.getByRole("list", { name: "What your plan allows" })).getAllByRole("listitem")

it("shows what was really used, with how it changed", async () => {
  await open()
  expect(screen.getByRole("heading", { name: "Usage", level: 1 })).toBeInTheDocument()
  expect(tiles().map((t) => t.firstChild?.textContent)).toEqual(["Memory", "Processor", "Disk", "Traffic", "AI"])
  expect(tiles()[0]).toHaveTextContent(/GB.*on average, .* at most/)
  expect(tiles()[4]).toHaveTextContent(/\$\d+\.\d\dcharged/)
  expect(screen.getByRole("img", { name: /^Memory per day, 7 days: \d/ })).toBeInTheDocument()
})

it("goes by the hour for a day, and has no line for the disk then", async () => {
  await open({ period: "24h" })
  expect(within(screen.getByRole("navigation", { name: "Period" })).getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
    ["24 hours", "/usage?period=24h"], ["7 days", "/usage"], ["30 days", "/usage?period=30d"],
  ])
  expect(screen.getByRole("link", { name: "24 hours" })).toHaveAttribute("aria-current", "page")
  expect(screen.getByRole("img", { name: /^Processor per hour, 24 hours/ })).toBeInTheDocument()
  expect(screen.queryByRole("img", { name: /^Disk/ })).not.toBeInTheDocument()
})

it("says which project and service uses it, the largest first", async () => {
  await open()
  const part = within(screen.getByRole("region", { name: "By project" }))
  const services = within(part.getByRole("list", { name: "Services of Atlas Docs" }))
  const lines = services.getAllByRole("listitem")
  expect(lines).toHaveLength(7)
  expect(lines.find((l) => l.textContent!.includes("cache"))).toHaveTextContent(/Memory .*Processor .*Disk .*Traffic -unknown$/)
  expect(lines.filter((l) => l.textContent!.includes("Staging"))).toHaveLength(2)
  // Only the first project is open.
  const all = document.querySelectorAll("details")
  expect([...all].map((d) => d.open)).toEqual([true, ...Array(all.length - 1).fill(false)])
})

it("never shows what isn't known as nothing", async () => {
  await answering<MeasuredUse>("/console/usage", (use) => {
    const by = use.dates.map(() => null)
    return {
      ...use, memory: { average: null, most: null, by }, cpu: { average: null, by }, disk: { now: null, missing: 2, by },
      traffic: { total: null, by }, ai: { total: null, by },
      projects: [{ ...use.projects[0], memory: null, cpu: null, disk: null, traffic: null, services: [] }],
    }
  })
  await open()
  expect(tiles().map((t) => t.textContent)).toEqual([
    "MemoryNot measured in this time", "ProcessorNot measured in this time", "DiskNot measured yet", "TrafficNot counted yet",
  ])
  expect(within(screen.getByRole("region", { name: "By project" })).getAllByText("unknown")).toHaveLength(4)
})

it("tells small use from none, and names what is gone or wasn't measured", async () => {
  await answering<MeasuredUse>("/console/usage", (use) => ({
    ...use, cpu: { ...use.cpu, average: 4 }, disk: { ...use.disk, missing: 1 }, memory: { average: 0, most: 0, by: use.dates.map((_, i) => (i ? null : 0)) },
    removed: { memory: 1024 ** 2, cpu: 40, traffic: null },
  }))
  await open()
  expect(tiles()[0]).toHaveTextContent("Memory0 MBon average, 0 MB at most")
  expect(tiles()[1]).toHaveTextContent("under 0.01 CPU")
  expect(tiles()[2]).toHaveTextContent("now, 1 service isn't measured yet")
  expect(screen.getByRole("img", { name: /^Memory per day, 7 days: 0 MB, unknown/ })).toBeInTheDocument()
  expect(screen.getByText("Removed since").parentElement).toHaveTextContent("Memory 1 MBProcessor 0.04 CPU")
})

it("says so when there are no apps", async () => {
  await answering<MeasuredUse>("/console/usage", (use) => ({ ...use, projects: [] }))
  await open()
  expect(screen.getByText("There are no apps yet.")).toBeInTheDocument()
})

it("keeps what the plan allows apart", async () => {
  await open()
  expect(within(screen.getByRole("region", { name: "Your plan" })).getByText("Pro")).toBeInTheDocument()
  expect(plan().map((r) => r.querySelector("[data-what]")?.textContent)).toEqual(["Apps", "Domains", "Mailboxes", "Mail storage"])
  expect(plan()[0]).toHaveTextContent("5 of 10")
  expect(plan()[0]).toHaveTextContent("New apps stop at the limit.")
  expect(plan()[1]).toHaveTextContent("3, no limit")
  expect(plan()[3]).toHaveTextContent("3.1 GB of 25.0 GB")
  expect(screen.getByRole("meter", { name: "Apps" })).toHaveAttribute("aria-valuenow", "50")
})

it("says a plan without mail allows none, rather than no limit", async () => {
  await answering<Usage>("/usage", (u) => ({ ...u, mailboxes_limit: 0, mail_storage_mb_limit: 0, mailboxes_used: 0, mail_storage_mb_used: 0 }))
  await open()
  expect(plan()[2]).toHaveTextContent("Your plan has no mailboxes")
  expect(plan()[3]).toHaveTextContent("Your plan has no mail storage")
  expect(within(plan()[2]).queryByRole("meter")).not.toBeInTheDocument()
})

it("doesn't call mailboxes unused when the mail server is silent", async () => {
  await answering<Usage>("/usage", (u) => ({ ...u, mailboxes_used: null, mail_storage_mb_used: null }))
  await open()
  expect(plan()[2]).toHaveTextContent("Unknown, 25 allowed")
  expect(within(plan()[2]).queryByRole("meter")).not.toBeInTheDocument()
  expect(screen.getByText("The mail server didn't answer, so its numbers aren't known now.")).toBeInTheDocument()
})
