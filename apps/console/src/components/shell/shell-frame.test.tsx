import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { Capabilities } from "@/contract/plugins"
import { initialsOf } from "@/components/ui/avatar"
import { api, resetSampleStore } from "@/lib/api-server"
import { iconFor } from "@/plugins/registry"
import { place } from "@/test/navigation"

import { ShellFrame } from "./shell-frame"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

let capabilities: Capabilities
beforeEach(async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
  place.pathname = "/projects"
  document.cookie = "tetra-menu=; path=/; max-age=0"
  capabilities = await api<Capabilities>("/meta/capabilities")
})
afterEach(() => vi.unstubAllEnvs())

const show = (narrow = false) =>
  render(<ShellFrame capabilities={capabilities} icons={{}} narrow={narrow}><h1>Here</h1></ShellFrame>)
const menu = () => screen.getByRole("navigation", { name: "Main" })

it("narrows the menu to icons and remembers it", async () => {
  show()
  const toggle = screen.getByRole("button", { name: "Narrow the menu" })
  expect(toggle).toHaveAttribute("aria-expanded", "true")
  await userEvent.click(toggle)
  expect(document.cookie).toContain("tetra-menu=narrow")
  expect(screen.getByRole("button", { name: "Widen the menu" })).toHaveAttribute("aria-expanded", "false")
  // The links keep their names for screen readers.
  expect(within(menu()).getAllByRole("link").map((l) => l.textContent)).toEqual(["Projects", "Marketplace", "LLM models", "Domains", "Analytics", "Activity", "Usage", "Settings"])
})

it("starts the way it was left, and answers the keyboard", async () => {
  show(true)
  expect(screen.getByRole("button", { name: "Widen the menu" })).toBeInTheDocument()
  await userEvent.keyboard("{Meta>}b{/Meta}")
  expect(screen.getByRole("button", { name: "Narrow the menu" })).toBeInTheDocument()
  expect(document.cookie).toContain("tetra-menu=wide")
})

it("says what an icon is when you rest on it, only while the menu is narrow", async () => {
  show(true)
  await userEvent.hover(within(menu()).getByRole("link", { name: "Domains" }))
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Domains")
})

it("has an icon for every item of both menus", () => {
  const spy = vi.spyOn(console, "error").mockImplementation(() => {})
  for (const item of [...capabilities.items.menu, ...capabilities.items.admin_sections]) expect(iconFor(item.id), item.id).toBeTruthy()
  expect(spy).not.toHaveBeenCalled()
  spy.mockRestore()
})

it("shortens a name to two letters", () => {
  expect(["Sam Reed", "sam", "Ana Maria de Souza", "  ", "marko@example.com"].map(initialsOf)).toEqual(["SR", "S", "AS", "?", "M"])
})
