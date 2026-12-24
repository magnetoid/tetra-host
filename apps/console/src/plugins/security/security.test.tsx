import { screen, within } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { Security } from "@/contract/security"
import { handle } from "@/sample/backend"
import { createStore } from "@/sample/store"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

let answer: Security | null
beforeEach(() => {
  answer = null
  const store = createStore(new Date())
  server.mockImplementation(async (path: string) =>
    answer && path.endsWith("/security") ? answer : structuredClone(handle(store, "GET", path, undefined, new Date()).body))
})

const open = async (project: string) =>
  renderServer(await TabPage({ params: Promise.resolve({ project, tab: "security" }), searchParams: Promise.resolve({}) }))
const part = (name: string) => within(screen.getByRole("region", { name }))

it("puts what needs attention first, with the way to put it right", async () => {
  await open("field-notes")
  const network = part("Needs attention").getByRole("heading", { name: "Apps share a network with other apps" }).closest("li")!
  expect(within(network).getByRole("link")).toHaveAttribute("href", expect.stringMatching(/^\/projects\/field-notes\/apps\/web\/deployments$/))
  expect(part("In order").getByText("No app can reach the server itself")).toBeInTheDocument()
})

it("says nothing needs attention by leaving that part out", async () => {
  answer = { checks: [{ id: "network", title: "Fine", text: "Good.", state: "ok", found: [] }] }
  await open("harbor-cafe")
  expect(screen.queryByRole("region", { name: "Needs attention" })).not.toBeInTheDocument()
})

it("doesn't count what couldn't be checked as in order", async () => {
  answer = { checks: [{ id: "network", title: "Networks couldn't be checked", text: "Later.", state: "unknown", found: [] }] }
  await open("harbor-cafe")
  expect(part("Needs attention").getByText("Networks couldn't be checked")).toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "In order" })).not.toBeInTheDocument()
})
