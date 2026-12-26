import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import AccountSectionPage from "@/app/(console)/account/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { AiApps } from "@/contract/ai-apps"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { AiAppsManager } from "./ai-apps-manager"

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

const open = async () =>
  renderServer(<>{await AccountSectionPage({ params: Promise.resolve({ section: "ai-apps" }) })}<Toaster /></>)
const names = async () => (await backend<AiApps>("/console/ai-apps")).keys.map((k) => k.name)

describe("AI apps", () => {
  it("is a page of the account beside the profile", async () => {
    await open()
    const pages = within(screen.getByRole("navigation", { name: "Your account" })).getAllByRole("link")
    expect(pages.map((a) => [a.textContent, a.getAttribute("aria-current")])).toEqual([["Your profile", null], ["AI apps", "page"]])
    expect(screen.getByText("https://panel.example.com/mcp")).toBeInTheDocument()
    expect(within(screen.getByRole("list", { name: "Your AI apps" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^Claude on my laptopOnly looksUntil .*, last used/),
      expect.stringMatching(/^Claude CodeMay changeUntil .*, last used/),
    ])
  })

  it("suggests an app that only looks, for 90 days", async () => {
    await open()
    expect(screen.getByRole("radio", { name: /^Only look/ })).toBeChecked()
    expect(screen.getByLabelText("Works for")).toHaveValue("90")
    expect(screen.getByRole("button", { name: "Make a key" })).toBeDisabled()
    await userEvent.type(screen.getByLabelText("Name"), " Cursor ")
    await userEvent.click(screen.getByRole("button", { name: "Make a key" }))
    expect(api).toHaveBeenCalledWith("/console/ai-apps", { method: "POST", body: { name: "Cursor", changes: false, days: 90 } })
  })

  it("shows the new key once, with what to do with it", async () => {
    await open()
    await userEvent.type(screen.getByLabelText("Name"), "Cursor")
    await userEvent.click(screen.getByRole("radio", { name: /^Look and make changes/ }))
    await userEvent.selectOptions(screen.getByLabelText("Works for"), "30")
    await userEvent.click(screen.getByRole("button", { name: "Make a key" }))
    const shown = within(await screen.findByRole("alertdialog", { name: "The key for Cursor" }))
    const key = shown.getByText(/^tetra_sample-key-\d+$/).textContent
    expect(shown.getByText(
      `claude mcp add --transport http tetra https://panel.example.com/mcp --header "Authorization: Bearer ${key}"`,
    )).toBeInTheDocument()
    expect(shown.getByText(/everybody in the organization would act as you/)).toBeInTheDocument()
    await userEvent.click(shown.getByRole("button", { name: "Done" }))
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument()
    expect(router.refresh).toHaveBeenCalled()
    expect(await names()).toContain("Cursor")
    expect(screen.getByRole("radio", { name: /^Only look/ })).toBeChecked()
  })

  it("says why a key wasn't made", async () => {
    await open()
    await userEvent.type(screen.getByLabelText("Name"), "claude code")
    await userEvent.click(screen.getByRole("button", { name: "Make a key" }))
    expect(await screen.findByText("You already have an AI app called claude code. Use another name.")).toBeInTheDocument()
    expect(screen.getByLabelText("Name")).toHaveValue("claude code")
  })

  it("disconnects one after asking", async () => {
    await open()
    await userEvent.click(screen.getByRole("button", { name: "Disconnect Claude Code" }))
    const ask = within(screen.getByRole("alertdialog", { name: "Disconnect Claude Code?" }))
    expect(await names()).toHaveLength(2)
    await userEvent.click(ask.getByRole("button", { name: "Disconnect" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    expect(await names()).toEqual(["Claude on my laptop"])
  })

  it("marks a key that ran out, and says when there are none", async () => {
    const { rerender } = await renderServer(<AiAppsManager address="https://a.example/mcp" keys={[
      { id: "1", name: "Old", changes: true, prefix: "", host: null, createdAt: "2026-01-01T00:00:00Z", lastUsedAt: null, expiresAt: "2026-04-01T00:00:00Z", expired: true },
    ]} />)
    expect(screen.getByRole("listitem")).toHaveTextContent(/^OldExpiredExpired 1 Apr.*, never used/)
    rerender(<AiAppsManager address="https://a.example/mcp" keys={[]} />)
    expect(screen.getByText("No AI apps yet.")).toBeInTheDocument()
  })

  it("isn't there while the plugin is off", async () => {
    await backend("/plugins/mcp", { method: "PUT", body: { enabled: false } })
    await open()
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument()
    await expect(backend("/console/ai-apps")).rejects.toThrow()
  })
})
