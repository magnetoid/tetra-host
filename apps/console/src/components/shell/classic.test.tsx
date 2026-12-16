import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { Capabilities } from "@/contract/plugins"
import { PLACES } from "@/contract/plugins"
import { api, resetSampleStore } from "@/lib/api-server"
import { screenFor } from "@/plugins/registry"
import { MANIFESTS } from "@/sample/manifests"
import { place } from "@/test/navigation"

import { Later, later } from "./later"
import { Rail } from "./rail"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let capabilities: Capabilities
beforeEach(async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
  place.pathname = "/projects"
  capabilities = await api<Capabilities>("/meta/capabilities")
})
afterEach(() => vi.unstubAllEnvs())

it("opens the classic dashboard for a screen that isn't here yet", () => {
  vi.stubEnv("NEXT_PUBLIC_CLASSIC", "1")
  render(<Later title="Your domains" text="Manage DNS records." classic="/domains" />)
  expect(screen.getByRole("link", { name: "Open in the classic dashboard" })).toHaveAttribute("href", "/classic/domains")
  expect(screen.queryByText(/isn't built/)).not.toBeInTheDocument()
})

it("says so when there is no classic dashboard, or no such screen in it", () => {
  const { unmount } = render(<Later title="Your domains" text="Manage DNS records." classic="/domains" />)
  expect(screen.getByText("This screen isn't built yet.")).toBeInTheDocument()
  expect(screen.queryByRole("link")).not.toBeInTheDocument()
  unmount()
  vi.stubEnv("NEXT_PUBLIC_CLASSIC", "1")
  render(<Later title="Analytics" text="Visitors." />)
  expect(screen.getByText("This screen isn't built yet.")).toBeInTheDocument()
})

it("links the classic dashboard from the menu", async () => {
  vi.stubEnv("NEXT_PUBLIC_CLASSIC", "1")
  const { rerender } = render(<Rail capabilities={capabilities} />)
  const link = () => screen.getByRole("link", { name: "Classic dashboard" })
  expect(link()).toHaveAttribute("href", "/classic/super-admin")
  rerender(<Rail capabilities={{ ...capabilities, person: { ...capabilities.person, role: "owner" } }} />)
  expect(link()).toHaveAttribute("href", "/classic/dashboard")
  await userEvent.click(screen.getByRole("button", { name: /Sam Reed/ }))
  expect(screen.getByRole("menuitem", { name: "Profile and security" })).toHaveAttribute("href", "/classic/account")
})

it("has no such links without one", () => {
  render(<Rail capabilities={capabilities} />)
  expect(screen.queryByRole("link", { name: "Classic dashboard" })).not.toBeInTheDocument()
})

it("leaves no screen that can only be done in the classic dashboard without a way there", () => {
  vi.stubEnv("NEXT_PUBLIC_CLASSIC", "1")
  expect(later("A", "B", "/x")).toBeTypeOf("function")
  const stuck: string[] = []
  for (const m of MANIFESTS) {
    for (const spot of PLACES) {
      for (const item of m.contributes[spot]) {
        const Screen = screenFor(spot, item.id) as (() => React.ReactNode) | undefined
        if (Screen?.name !== "LaterScreen" && Screen?.name !== "LaterPage") continue
        const { unmount } = render(<>{Screen()}</>)
        if (!screen.queryByRole("link", { name: "Open in the classic dashboard" })) stuck.push(`${spot} ${item.id}`)
        unmount()
      }
    }
  }
  expect(stuck).toEqual([])
})
