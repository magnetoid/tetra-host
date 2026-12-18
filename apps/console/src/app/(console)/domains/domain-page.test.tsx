import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { api as backend, resetSampleStore } from "@/lib/api-server"
import type { Redirected } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import DomainPage from "./[name]/[tab]/page"
import DomainHome from "./[name]/page"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const open = async (name: string, tab: string) =>
  renderServer(await DomainPage({ params: Promise.resolve({ name, tab }), searchParams: Promise.resolve({}) }))

it("shows the tabs that plugins add", async () => {
  await open("harborcafe.example", "dns")
  expect(screen.getByRole("heading", { level: 1, name: "harborcafe.example" })).toBeInTheDocument()
  const tabs = within(screen.getByRole("navigation", { name: "Domain" })).getAllByRole("link")
  expect(tabs.map((t) => [t.textContent, t.getAttribute("href"), t.getAttribute("aria-current")])).toEqual([
    ["DNS", "/domains/harborcafe.example/dns", "page"], ["Web", "/domains/harborcafe.example/web", null],
    ["Mail", "/domains/harborcafe.example/mail", null],
  ])
})

it("opens the first tab by itself", async () => {
  const going = await DomainHome({ params: Promise.resolve({ name: "harborcafe.example" }) }).catch((e: Redirected) => e)
  expect((going as Redirected).to).toBe("/domains/harborcafe.example/dns")
})

it("says so when there is no such domain or tab", async () => {
  const { unmount } = await open("nobody.example", "dns")
  expect(screen.getByRole("heading", { name: "Domain not found." })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Go to Domains" })).toHaveAttribute("href", "/domains")
  unmount()
  await open("harborcafe.example", "nothing")
  expect(screen.getByRole("heading", { name: /This page isn't available/ })).toBeInTheDocument()
})

it("has nothing to open when Domains is off", async () => {
  await backend("/plugins/domains", { method: "PUT", body: { enabled: false, with: ["mail"] } })
  const { unmount } = await open("harborcafe.example", "dns")
  expect(screen.getByRole("heading", { name: /Its plugin may be switched off/ })).toBeInTheDocument()
  unmount()
  await renderServer(await DomainHome({ params: Promise.resolve({ name: "harborcafe.example" }) }))
  expect(screen.getByRole("heading", { name: /Its plugin may be switched off/ })).toBeInTheDocument()
})
