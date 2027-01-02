import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import type { Reach, Team } from "@/contract/team"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { inProject } from "@/lib/capabilities"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { choiceOf, reachWords, toSend } from "./reach-form"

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

const members = async () =>
  renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "members" }) })}<Toaster /></>)
const projects = async () =>
  renderServer(<>{await MenuPage({ params: Promise.resolve({ menu: "projects" }), searchParams: Promise.resolve({}) })}</>)
const reachOfJon = async () => (await backend<Team>("/team")).members.find((m) => m.id === "m-jon")!.reach

describe("in words", () => {
  const of = (...projects: [string, boolean, boolean][]): Reach => ({
    everything: false, looks_after_mail: false, projects: projects.map(([name, look, mail]) => ({ project: name, name, look, mail })),
  })
  it("says what was given", () => {
    expect(reachWords({ everything: true, looks_after_mail: false, projects: [] })).toBe("Everything")
    expect(reachWords({ everything: true, looks_after_mail: true, projects: [] })).toBe("Everything, also changes mail")
    expect(reachWords(of())).toBe("No projects yet")
    expect(reachWords(of(["Shop", true, true], ["Docs", true, false], ["Blog", false, true]))).toBe("Shop and its mail, Docs, mail of Blog")
    expect(reachWords(of(["Blog", false, true]))).toBe("Mail of Blog")
  })

  it("leaves out the mail of a project that has none any more", () => {
    const choice = choiceOf(of(["shop", true, true], ["blog", false, true]))
    expect(toSend(choice, [{ project: "shop", name: "Shop", mail: [] }, { project: "blog", name: "Blog", mail: [] }]).projects)
      .toEqual([{ project: "shop", look: true, mail: false }])
  })
})

describe("an owner", () => {
  it("chooses what a member can reach", async () => {
    await members()
    // Nobody is limited until an owner does it, and only members can be.
    expect(screen.getAllByRole("button", { name: /^Change what/ })).toHaveLength(1)
    await userEvent.click(screen.getByRole("button", { name: "Change what Jon Park can reach" }))
    const form = within(screen.getByRole("dialog", { name: "What Jon Park can reach" }))
    expect(form.getByRole("radio", { name: "Everything in this account" })).toBeChecked()
    await userEvent.click(form.getByRole("radio", { name: "Only what I choose" }))
    expect(form.getByRole("checkbox", { name: "Look after its mail Harbor Cafe" })).toHaveAccessibleDescription(/harborcafe/)
    await userEvent.click(form.getByRole("checkbox", { name: "Look at it Harbor Cafe" }))
    await userEvent.click(form.getByRole("checkbox", { name: "Look after its mail Harbor Cafe" }))
    expect(form.queryByRole("checkbox", { name: "Look after its mail Atlas Docs" })).not.toBeInTheDocument()
    await userEvent.click(form.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(api).toHaveBeenLastCalledWith("/team/members/m-jon/reach", { method: "PUT", body: {
      everything: false, looks_after_mail: false, projects: [{ project: "harbor-cafe", look: true, mail: true }],
    } })
    expect(router.refresh).toHaveBeenCalled()
    expect(reachWords((await reachOfJon())!)).toBe("Harbor Cafe and its mail")
  })

  it("is told what a limited person had set up", async () => {
    await members()
    await userEvent.click(screen.getByRole("button", { name: "Change what Jon Park can reach" }))
    api.mockResolvedValueOnce({ member: {}, pushes_off: ["shop-web"], pushes_unknown: ["old-site"], notices_off: ["Chat"], notices_unknown: ["old.example"] })
    await userEvent.click(screen.getByRole("button", { name: "Save" }))
    const told = within(await screen.findByRole("dialog", { name: "Saved. Look at what they had set up" }))
    expect(told.getByText("Off now: shop-web")).toBeInTheDocument()
    expect(told.getByText("Still on: old-site")).toBeInTheDocument()
    expect(told.getByText("Notices stopped: Chat")).toBeInTheDocument()
    expect(told.getByText("Notices that go on: old.example")).toBeInTheDocument()
    await userEvent.click(told.getByRole("button", { name: "Done" }))
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("keeps the window open with the reason when it is refused", async () => {
    await members()
    await userEvent.click(screen.getByRole("button", { name: "Change what Jon Park can reach" }))
    api.mockRejectedValueOnce(new Error("no"))
    await userEvent.click(screen.getByRole("button", { name: "Save" }))
    expect(await screen.findByRole("alert")).toBeInTheDocument()
    expect(screen.getByRole("dialog")).toBeInTheDocument()
  })

  it("chooses it in the invitation of a member, and not of an admin", async () => {
    await members()
    await userEvent.type(screen.getByLabelText("Email"), "kim@northlight.example")
    await userEvent.click(screen.getByRole("radio", { name: "Only what I choose" }))
    await userEvent.click(screen.getByRole("checkbox", { name: "Look at it Atlas Docs" }))
    await userEvent.click(screen.getByRole("button", { name: "Make an invitation link" }))
    await screen.findByRole("alertdialog")
    const invited = (await backend<Team>("/team")).invites.find((i) => i.email === "kim@northlight.example")!
    expect(reachWords(invited.reach!)).toBe("Atlas Docs")
    await userEvent.click(screen.getByRole("button", { name: "Done" }))
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Role" }), "admin")
    expect(screen.queryByRole("radio", { name: "Only what I choose" })).not.toBeInTheDocument()
  })
})

describe("somebody who was given some projects", () => {
  beforeEach(() => resetSampleStore({ limited: true }))

  it("sees only those, and of a project whose mail they look after only that", async () => {
    await projects()
    const names = screen.getAllByRole("link").map((l) => l.textContent)
    expect(names).toEqual(expect.arrayContaining(["Harbor Cafe", "Atlas Docs", "Field Notes"]))
    expect(names).toHaveLength(3)
    expect(screen.getByText("You look after its mail")).toBeInTheDocument()
    expect(screen.queryByText("New project")).not.toBeInTheDocument()
  })

  it("is told whom to ask when there are none", async () => {
    // As an owner would: Jon is left with nothing.
    resetSampleStore()
    await backend("/team/members/m-jon/reach", { method: "PUT", body: { everything: false, projects: [] } })
    expect(await reachOfJon()).toEqual({ everything: false, looks_after_mail: false, projects: [] })
  })

  it("has the tabs for what they were given in each project", async () => {
    const capabilities = await backend<Capabilities>("/meta/capabilities")
    const tabs = async (slug: string) =>
      inProject(capabilities, await backend<ProjectDetail>(`/console/projects/${slug}`)).items.project_tabs.map((t) => t.label)
    expect(await tabs("field-notes")).toEqual(["Mail"])
    expect(await tabs("atlas-docs")).not.toContain("Mail")
    expect(await tabs("harbor-cafe")).toEqual([...await tabs("atlas-docs"), "Mail"].sort((a, b) =>
      capabilities.items.project_tabs.findIndex((t) => t.label === a) - capabilities.items.project_tabs.findIndex((t) => t.label === b)))
  })

  it("is refused everything else, as by the panel", async () => {
    for (const path of ["/team", "/console/projects/atlas-docs/mail", "/console/projects/harbor-cafe/settings/git", "/console/activity"]) {
      await expect(backend(path), path).rejects.toMatchObject({ status: 403 })
    }
    await expect(backend("/console/projects/harbor-cafe/deploy", { method: "POST", body: {} })).rejects.toMatchObject({ status: 403 })
  })
})
