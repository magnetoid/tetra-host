import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import { resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const open = async () => renderServer(await MenuPage({ params: Promise.resolve({ menu: "usage" }), searchParams: Promise.resolve({}) }))

it("shows what the team uses against its plan", async () => {
  await open()
  expect(screen.getByRole("heading", { name: "Usage", level: 1 })).toBeInTheDocument()
  expect(screen.getByText("Your plan is Pro.")).toBeInTheDocument()
  const rows = within(screen.getByRole("list", { name: "What you use" })).getAllByRole("listitem")
  expect(rows.map((r) => r.querySelector("[data-what]")?.textContent)).toEqual([
    "Apps", "Memory", "Processor", "Disk", "Domains", "Mailboxes", "Mail storage",
  ])
  expect(rows[0]).toHaveTextContent("5 of 10")
  expect(rows[0]).toHaveTextContent("New apps stop at the limit.")
  expect(rows[1]).toHaveTextContent("1.5 GB of 4.0 GB")
  expect(rows[2]).toHaveTextContent("1.9 of 4 CPUs")
  expect(screen.getByRole("meter", { name: "Apps" })).toHaveAttribute("aria-valuenow", "50")
})

it("says when there is no limit", async () => {
  await open()
  const rows = within(screen.getByRole("list", { name: "What you use" })).getAllByRole("listitem")
  expect(rows[4]).toHaveTextContent("3, no limit")
  expect(within(rows[4]).queryByRole("meter")).not.toBeInTheDocument()
})

it("says a plan without mail allows none, rather than no limit", async () => {
  const server = await import("@/lib/api-server")
  const real = server.api
  vi.spyOn(server, "api").mockImplementation(async (path: string, ...rest: unknown[]) => {
    const answer = await (real as (...args: unknown[]) => Promise<unknown>)(path, ...rest)
    if (path !== "/usage") return answer
    return { ...(answer as object), mailboxes_limit: 0, mail_storage_mb_limit: 0, mailboxes_used: 0, mail_storage_mb_used: 0 }
  })
  await open()
  const rows = within(screen.getByRole("list", { name: "What you use" })).getAllByRole("listitem")
  expect(rows[5]).toHaveTextContent("Your plan has no mailboxes")
  expect(rows[6]).toHaveTextContent("Your plan has no mail storage")
  expect(within(rows[5]).queryByRole("meter")).not.toBeInTheDocument()
})
