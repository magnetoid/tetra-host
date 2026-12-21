import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Activity, Team } from "@/contract/team"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { ActivityList } from "./activity-list"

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

const settings = async (section: string) =>
  renderServer(<>{await SettingsPage({ params: Promise.resolve({ section }) })}<Toaster /></>)

describe("Activity", () => {
  it("says who did what, by day", async () => {
    await renderServer(<>{await MenuPage({ params: Promise.resolve({ menu: "activity" }) })}<Toaster /></>)
    expect(screen.getByRole("heading", { name: "Activity", level: 1 })).toBeInTheDocument()
    expect(screen.getByText("turned on deploys on push for harbor-cafe-web")).toBeInTheDocument()
    expect(screen.getByText("turned on deploys on push for harbor-cafe-web").closest("p")).toHaveTextContent(/^Ada Lind turned on/)
    // 48 events in the sample, 50 to a page: all of them at once.
    expect(screen.getAllByRole("listitem")).toHaveLength(48)
    expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument()
  })
})

describe("Members", () => {
  it("lists the team and changes a role", async () => {
    await settings("members")
    const people = within(screen.getByRole("list", { name: "People in the team" }))
    expect(people.getAllByRole("listitem").map((li) => li.querySelector("p")?.textContent)).toEqual([
      "Sam Reed (you)", "Ada Lind", "Jon Park",
    ])
    await userEvent.selectOptions(people.getByRole("combobox", { name: "Role of Jon Park" }), "admin")
    expect(api).toHaveBeenCalledWith("/team/members/m-jon/role", { method: "POST", body: { role: "admin" } })
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  })

  it("makes an invitation link and shows it once", async () => {
    await settings("members")
    await userEvent.type(screen.getByLabelText("Email"), "kim@northlight.example")
    await userEvent.click(screen.getByRole("button", { name: "Make an invitation link" }))
    const shown = await screen.findByRole("alertdialog", { name: "Send this link to kim@northlight.example" })
    expect(within(shown).getByText(/\/auth\/accept-invite\?token=sample-/)).toBeInTheDocument()
    expect((await backend<Team>("/team")).invites.map((i) => i.email)).toContain("kim@northlight.example")
  })

  it("removes someone after asking", async () => {
    await settings("members")
    await userEvent.click(screen.getByRole("button", { name: "Remove Ada Lind" }))
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Remove Ada Lind?" })).getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    expect((await backend<Team>("/team")).members.find((m) => m.id === "m-ada")?.is_active).toBe(false)
  })
})

describe("General", () => {
  it("renames the team", async () => {
    await settings("general")
    const name = screen.getByLabelText("Team name")
    await userEvent.clear(name)
    await userEvent.type(name, "Northlight")
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }))
    expect(api).toHaveBeenCalledWith("/console/team", { method: "PATCH", body: { name: "Northlight" } })
    await waitFor(async () => expect((await backend<{ name: string }>("/console/team")).name).toBe("Northlight"))
  })
})

describe("Activity pages", () => {
  it("shows older events on request", async () => {
    const page = await backend<Activity>("/console/activity?limit=20")
    await renderServer(<><ActivityList first={page} names={{}} teamSlug="northlight" /><Toaster /></>)
    expect(screen.getAllByRole("listitem")).toHaveLength(20)
    await userEvent.click(screen.getByRole("button", { name: "Show older" }))
    await waitFor(() => expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument())
    expect(screen.getAllByRole("listitem")).toHaveLength(48)
    expect(api).toHaveBeenCalledWith(`/console/activity?before=${encodeURIComponent(page.events[19].at)}`)
  })
})
