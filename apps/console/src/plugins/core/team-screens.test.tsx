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
vi.mock("next/headers", () => ({ headers: async () => new Headers({ Host: "console.example", "X-Forwarded-Proto": "https" }) }))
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
    await renderServer(<>{await MenuPage({ params: Promise.resolve({ menu: "activity" }), searchParams: Promise.resolve({}) })}<Toaster /></>)
    expect(screen.getByRole("heading", { name: "Activity", level: 1 })).toBeInTheDocument()
    expect(screen.getByText("turned on deploys on push for harbor-cafe-web")).toBeInTheDocument()
    expect(screen.getByText("turned on deploys on push for harbor-cafe-web").closest("p")).toHaveTextContent(/^Ada Lind turned on/)
    expect(screen.getByText(/^changed variables of atlas-docs-api/).closest("p")).toHaveTextContent(/^Ada Lind through Claude Code changed/)
    // 48 events in the sample, 50 to a page: all of them at once.
    expect(screen.getAllByRole("listitem")).toHaveLength(48)
    expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument()
  })
})

describe("Members", () => {
  it("lists the team and changes a role", async () => {
    await settings("members")
    const people = within(screen.getByRole("table", { name: "People in the team" }))
    expect(people.getAllByRole("row").slice(1).map((row) => row.querySelector("p")?.textContent)).toEqual([
      "Sam Reed (you)", "Ada Lind", "Jon Park",
    ])
    await userEvent.selectOptions(people.getByRole("combobox", { name: "Role of Jon Park" }), "admin")
    expect(api).toHaveBeenCalledWith("/team/members/m-jon/role", { method: "POST", body: { role: "admin" } })
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  })

  it("lets an owner make another one after asking, and change that back", async () => {
    const { unmount } = await settings("members")
    const roles = () => screen.getAllByRole("combobox", { name: /^Role of/ }).map((e) => e.getAttribute("aria-label"))
    // One's own role stays, and an invitation makes no owner.
    expect(roles()).toEqual(["Role of Ada Lind", "Role of Jon Park"])
    expect(within(screen.getByRole("combobox", { name: "Role" })).queryByRole("option", { name: "Owner" })).not.toBeInTheDocument()
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Role of Ada Lind" }), "owner")
    expect(api).not.toHaveBeenCalled()
    const ask = within(screen.getByRole("alertdialog", { name: "Make Ada Lind an owner?" }))
    expect(ask.getByText("Ada Lind can then do everything in Northlight Studio, also remove other owners.")).toBeInTheDocument()
    await userEvent.click(ask.getByRole("button", { name: "Make owner" }))
    expect(api).toHaveBeenCalledWith("/team/members/m-ada/role", { method: "POST", body: { role: "owner" } })
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    unmount()

    await settings("members")
    expect(roles()).toEqual(["Role of Ada Lind", "Role of Jon Park"])
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Role of Ada Lind" }), "admin")
    expect(api).toHaveBeenLastCalledWith("/team/members/m-ada/role", { method: "POST", body: { role: "admin" } })
  })

  it("shows how many AI apps people have and disconnects them after asking", async () => {
    await settings("members")
    expect(screen.queryByRole("button", { name: "Disconnect the AI apps of Jon Park" })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Disconnect the AI apps of Ada Lind" }))
    const ask = within(screen.getByRole("alertdialog", { name: "Disconnect 2 AI apps of Ada Lind?" }))
    await userEvent.click(ask.getByRole("button", { name: "Disconnect" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    const team = await backend<Team>("/team")
    expect(team.members.map((m) => m.ai_apps)).toEqual([2, 0, 0])
  })

  it("makes an invitation link and shows it once", async () => {
    await settings("members")
    await userEvent.type(screen.getByLabelText("Email"), "kim@northlight.example")
    await userEvent.click(screen.getByRole("button", { name: "Make an invitation link" }))
    const shown = await screen.findByRole("alertdialog", { name: "An invitation is on its way to kim@northlight.example" })
    expect(within(shown).getByText(/^You can also send this link yourself\./)).toBeInTheDocument()
    expect(within(shown).getByText(/\/auth\/accept-invite\?token=sample-/)).toBeInTheDocument()
    expect((await backend<Team>("/team")).invites.map((i) => i.email)).toContain("kim@northlight.example")
  })

  it("says to send the link when the panel didn't mail it", async () => {
    await backend("/admin/mail", { method: "PUT", body: { host: "smtp.northlight.example", port: 587, security: "starttls", from_address: "no-reply@northlight.example", enabled: false } })
    await settings("members")
    await userEvent.type(screen.getByLabelText("Email"), "kim@northlight.example")
    await userEvent.click(screen.getByRole("button", { name: "Make an invitation link" }))
    expect(await screen.findByRole("alertdialog", { name: "Send this link to kim@northlight.example" })).toBeInTheDocument()
  })

  it("removes someone after asking", async () => {
    await settings("members")
    await userEvent.click(screen.getByRole("button", { name: "Remove Ada Lind" }))
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Remove Ada Lind?" })).getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    expect((await backend<Team>("/team")).members.find((m) => m.id === "m-ada")?.is_active).toBe(false)
  })
})

describe("Single sign-on", () => {
  const save = () => userEvent.click(screen.getByRole("button", { name: "Save single sign-on" }))

  it("is set up by an owner, with the addresses the identity provider and the team need", async () => {
    const { unmount } = await settings("members")
    await userEvent.click(screen.getByRole("button", { name: "Set up single sign-on" }))
    expect(screen.getByText("https://console.example/auth/sso/callback")).toBeInTheDocument()
    expect(screen.queryByText("Sign-in link for your team")).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText("Issuer"), "https://id.example")
    await userEvent.type(screen.getByLabelText("Client ID"), "tetra")
    await userEvent.click(screen.getByRole("switch", { name: "People can sign in this way" }))
    // Switched on without a secret, nobody could sign in.
    await save()
    expect(screen.getByRole("alert")).toHaveTextContent("Fill in the issuer, the client ID and the client secret")
    expect(api).not.toHaveBeenCalledWith("/sso", expect.objectContaining({ method: "PUT" }))
    await userEvent.type(screen.getByLabelText("Client secret"), "made-up")
    await save()
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
    expect(api).toHaveBeenCalledWith("/sso", { method: "PUT", body: {
      provider_label: "OpenID Connect", issuer: "https://id.example", client_id: "tetra", client_secret: "made-up",
      allowed_domains: "", default_role: "member", new_people_reach: "chosen", enabled: true,
    } })
    // Not kept on the page.
    expect(screen.getByLabelText("Client secret")).toHaveValue("")
    unmount()

    await settings("members")
    expect(screen.getByText("https://console.example/auth/sso/northlight/login")).toBeInTheDocument()
    expect(screen.getByText("One is stored. Leave this empty to keep it.")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Remove" }))
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Remove single sign-on?" })).getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(api).toHaveBeenCalledWith("/sso", { method: "DELETE" }))
    expect(await screen.findByRole("button", { name: "Set up single sign-on" })).toBeInTheDocument()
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
  it("has words for an account that was made", async () => {
    const event = { id: "e", actor: "sam@northlight.example", action: "account.create", target: "northlight", details: "", at: "2026-12-01T10:00:00Z", through: "" }
    await renderServer(<ActivityList first={{ events: [event], more: false }} names={{}} teamSlug="northlight" />)
    expect(screen.getByText("made this account")).toBeInTheDocument()
  })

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
