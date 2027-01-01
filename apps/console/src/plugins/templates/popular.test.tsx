import { cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import type { PopularApps } from "@/contract/templates"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { place, router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { Popular } from "./popular"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

const open = async (search: Record<string, string>) => {
  cleanup()
  place.search = new URLSearchParams(search).toString()
  await renderServer(await MenuPage({ params: Promise.resolve({ menu: "marketplace" }), searchParams: Promise.resolve(search) }))
}
const names = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("link")[0].textContent)
const row = (name: string) => screen.getByRole("link", { name: new RegExp(`^${name}`) }).closest<HTMLElement>("tr")!
const empty: PopularApps = { counted_at: "2027-01-02T05:47:00Z", today: [], top: [], hidden: [] }

it("leads from the apps to both lists, and keeps the project", async () => {
  await open({ project: "harbor-cafe", search: "blog" })
  const tabs = within(screen.getByRole("navigation", { name: "Lists of apps" })).getAllByRole("link")
  expect(tabs.map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])).toEqual([
    ["All apps", "/marketplace?project=harbor-cafe", "page"],
    ["Popular today", "/marketplace?project=harbor-cafe&list=today", null],
    ["Top 100", "/marketplace?project=harbor-cafe&list=top", null],
  ])
})

it("shows who got the most stars today, and who has the most", async () => {
  await open({ list: "today" })
  expect(names()).toEqual(["n8n", "photo-box (opens in a new tab)", "Uptime Kuma", "Grafana", "Ghost"])
  expect(row("n8n")).toHaveTextContent("216,187")
  expect(row("n8n")).toHaveTextContent("+320")
  await open({ list: "top" })
  expect(names().slice(0, 2)).toEqual(["n8n", "Uptime Kuma"])
  expect(names()).toHaveLength(7)
  // Nobody knows yet what it got today, and that isn't nothing.
  expect(within(row("home-page")).getByText("Not known yet")).toBeInTheDocument()
  expect(row("team-chat")).toHaveTextContent("−2")
})

it("installs ours, and leads to GitHub for the others", async () => {
  await open({ list: "top", project: "harbor-cafe" })
  expect(within(row("n8n")).getByRole("link", { name: "Install n8n" }))
    .toHaveAttribute("href", "/marketplace?project=harbor-cafe&list=top&app=n8n")
  expect(within(row("photo-box")).queryByRole("link", { name: /Install/ })).not.toBeInTheDocument()
  expect(within(row("photo-box")).getByRole("link", { name: /^View on GitHub/ })).toHaveAttribute("href", "https://github.com/example/photo-box")
  await open({ list: "top", app: "ghost" })
  await userEvent.click(within(screen.getByRole("dialog", { name: "Ghost" })).getByRole("button", { name: "Close" }))
  expect(window.location.search).toBe("?list=top")
})

it("lets a platform admin hide one and show it again", async () => {
  await open({ list: "top" })
  await userEvent.click(within(row("photo-box")).getByRole("button", { name: "Hide example/photo-box" }))
  expect(api).toHaveBeenCalledWith("/marketplace/popular/hidden", { method: "PUT", body: { repo: "example/photo-box", hidden: true } })
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(screen.getByText(/^The apps to host yourself/)).toHaveFocus()
  await open({ list: "top" })
  expect(names()).not.toContain("photo-box (opens in a new tab)")
  await userEvent.click(screen.getByRole("button", { name: "Show again: example/photo-box" }))
  await open({ list: "top" })
  expect(names()).toContain("photo-box (opens in a new tab)")
})

it("has nothing to hide for anybody else", async () => {
  await renderServer(<Popular list="top" found={await backend<PopularApps>("/marketplace/popular")} from={{}} mayHide={false} />)
  expect(screen.queryByRole("button")).not.toBeInTheDocument()
})

it("says why a list is empty", async () => {
  await renderServer(<Popular list="top" found={{ ...empty, counted_at: null }} from={{}} mayHide={false} />)
  expect(screen.getByText("Nothing was counted yet")).toBeInTheDocument()
  cleanup()
  await renderServer(<Popular list="today" found={empty} from={{}} mayHide={false} />)
  expect(screen.getByText("Nothing for today yet")).toBeInTheDocument()
  cleanup()
  await renderServer(<Popular list="top" found={empty} from={{}} mayHide={false} />)
  expect(screen.getByText("No apps in this list")).toBeInTheDocument()
})
