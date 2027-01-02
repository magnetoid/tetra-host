import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import NewPage from "@/app/(console)/new/[item]/page"
import SettingsSectionPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { AppOnGitHub, GitHubOfTeam, GitHubRepositories, GitHubSetup } from "@/contract/github"
import { ApiError } from "@/lib/errors"
import { openAdmin, setStage, stage } from "@/test/admin"
import { appSettings } from "@/test/app-pages"
import { place, router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
const leave = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))
vi.mock("@/lib/leave-for", async (original) => ({ ...(await original<object>()), leaveForGitHub: leave }))

beforeEach(() => {
  vi.clearAllMocks()
  place.search = ""
  setStage(client, server)
})

const setUp = () => void (stage.store.github.madeAt = "2026-12-30T10:00:00Z")
const connect = () => { setUp(); stage.store.github.connectedAt = "2026-12-31T10:00:00Z" }
const openNew = async (search: Record<string, string> = {}) =>
  renderServer(<>{await NewPage({ params: Promise.resolve({ item: "project" }), searchParams: Promise.resolve(search) })}<Toaster /></>)
const openTeam = async () =>
  renderServer(<>{await SettingsSectionPage({ params: Promise.resolve({ section: "github" }) })}<Toaster /></>)
const openGit = async () => renderServer(<>{await appSettings("harbor-cafe", "git")}<Toaster /></>)
const button = (name: string | RegExp) => screen.getByRole("button", { name })
const posted = () => client.mock.calls.filter(([path]) => path === "/github/apps")

/** Changes one answer of the backend. */
function answers<T>(path: string, change: Partial<T>) {
  stage.answer = (asked, body) => (asked.startsWith(path) ? { ...(body as T), ...change } : body)
}

it("asks for an address while GitHub isn't set up", async () => {
  stage.role = "owner"
  await openNew()
  expect(screen.getByLabelText("Git repository")).toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "From GitHub" })).not.toBeInTheDocument()
})

it("shows a platform admin where to set it up", async () => {
  await openNew()
  expect(screen.getByLabelText("Git repository")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "From GitHub" })).toHaveAttribute("href", "/new/project?from=repositories")
  await openNew({ from: "repositories" })
  expect(screen.getByRole("link", { name: "Set up GitHub" })).toHaveAttribute("href", "/admin/github")
})

it("still takes an address when GitHub can't be asked", async () => {
  connect()
  vi.spyOn(console, "error").mockImplementation(() => {})
  stage.refused = "/github"
  await openNew()
  expect(screen.getByLabelText("Git repository")).toBeInTheDocument()
})

it("offers to connect, and comes back to the same place", async () => {
  setUp()
  window.history.replaceState(null, "", "/new/project?project=atlas-docs&github=cancelled")
  place.search = "github=cancelled"
  await openNew({ project: "atlas-docs" })
  expect(screen.getByText(/came back from GitHub without finishing/)).toBeInTheDocument()
  await userEvent.click(button("Connect GitHub"))
  expect(client).toHaveBeenCalledWith("/github/connect", { method: "POST", body: { backTo: "/new/project?project=atlas-docs", choose: false } })
  expect(leave).toHaveBeenCalledWith({ address: "/auth/github/callback?code=sample&state=sample", manifest: "" })
  expect(button("Connect GitHub")).toBeDisabled()
})

it("only tells a member whom to ask", async () => {
  setUp()
  stage.role = "member"
  await openNew()
  expect(screen.getByText(/An owner or admin of your team can connect it/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Connect GitHub" })).not.toBeInTheDocument()
})

it("deploys a repository with one click", async () => {
  connect()
  await openNew()
  const list = within(screen.getByRole("list", { name: "Repositories" }))
  expect(list.getAllByRole("listitem")).toHaveLength(30)
  await userEvent.dblClick(button("Deploy northlight/booking-calendar"))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith(
    expect.stringMatching(/^\/projects\/booking-calendar\/apps\/booking-calendar\/deployments\?id=d\d+$/),
  ))
  expect(posted()).toEqual([["/github/apps", {
    method: "POST", body: { repositoryId: 2, name: "booking-calendar", branch: "main", project: "", pushes: true, previews: false },
  }]])
  expect(button("Deploy northlight/press-kit")).toBeDisabled()
})

it("puts the app where it was started from", async () => {
  connect()
  await openNew({ project: "atlas-docs", env: "staging" })
  expect(screen.getByText("Goes to Atlas Docs, Staging.")).toBeInTheDocument()
  await userEvent.click(button("Deploy northlight/press-kit"))
  await waitFor(() => expect(router.push).toHaveBeenCalled())
  expect(posted()[0][1].body).toMatchObject({ project: "atlas-docs", environment: "staging" })
})

it("says why it couldn't, where the name can be changed", async () => {
  connect()
  await openNew()
  client.mockImplementationOnce(async () => { throw new ApiError(409, { detail: "A project named 'press-kit' already exists." }) })
  await userEvent.click(button("Deploy northlight/press-kit"))
  const dialog = within(await screen.findByRole("dialog", { name: "Deploy northlight/press-kit" }))
  expect(dialog.getByText("A project named 'press-kit' already exists.")).toBeInTheDocument()
  await userEvent.clear(dialog.getByLabelText("Project name"))
  await userEvent.type(dialog.getByLabelText("Project name"), "Press")
  await userEvent.click(dialog.getByRole("checkbox", { name: "Make a preview of each other branch" }))
  await userEvent.click(dialog.getByRole("button", { name: "Deploy" }))
  await waitFor(() => expect(router.push).toHaveBeenCalled())
  expect(posted()[1][1].body).toMatchObject({ name: "Press", previews: true })
})

it("searches on the server and shows more when asked", async () => {
  connect()
  await openNew()
  await userEvent.click(button("Show more of 35"))
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(35))
  await userEvent.type(screen.getByLabelText("Find a repository"), "press")
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(1))
  await userEvent.type(screen.getByLabelText("Find a repository"), "zzz")
  expect(await screen.findByText("No repository has these words in its name.")).toBeInTheDocument()
})

it("says which repositories are private, used already or known for too long", async () => {
  connect()
  const one = { name: "acme/a", private: true, defaultBranch: "main", pushedAt: null, fresh: true, apps: [] }
  answers<GitHubRepositories>("/github/repositories", {
    repositories: [{ ...one, id: 1 }, { ...one, id: 2, name: "acme/b", private: false, fresh: false, apps: ["shop", "blog"] }], total: 2, pages: 1,
  })
  await openNew()
  const [a, b] = screen.getAllByRole("listitem")
  expect(a).toHaveTextContent("PrivateNothing pushed yet")
  expect(b).toHaveTextContent("deployed as shop, blog")
  expect(b).toHaveTextContent("Refresh the list to deploy it")
  expect(screen.queryByRole("button", { name: "Deploy acme/b" })).not.toBeInTheDocument()
})

it("lets a member look at repositories only", async () => {
  connect()
  stage.role = "member"
  await openNew()
  expect(screen.getAllByRole("listitem")).toHaveLength(30)
  expect(screen.queryByRole("button", { name: /Deploy|Options|Refresh|Choose/ })).not.toBeInTheDocument()
})

it("shows a team its connection and ends it after asking", async () => {
  connect()
  answers<GitHubOfTeam>("/github", {
    connections: [{
      id: "northlight", account: "northlight", connectedBy: "sam@northlight.example", githubLogin: "ada-north", connectedAt: "2026-12-31T10:00:00Z",
      suspended: true, repositories: 1, leftOut: 2, apps: ["shop"],
    }],
  })
  await openTeam()
  const row = screen.getByRole("listitem")
  for (const text of ["Paused at GitHub", "1 repository, connected", "Apps: shop", "2 repositories were left out"]) expect(row).toHaveTextContent(text)
  await userEvent.click(button("Disconnect northlight"))
  const ask = await screen.findByRole("alertdialog", { name: "Disconnect northlight?" })
  expect(ask).toHaveTextContent("shop can't be deployed until you connect it again, but goes on running.")
  await userEvent.click(within(ask).getByRole("button", { name: "Disconnect" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(client).toHaveBeenCalledWith("/github/connections/northlight", { method: "DELETE" })
})

it("moves an app over from its own webhook, which is then deleted at GitHub", async () => {
  connect()
  await openGit()
  await userEvent.click(button("Use the connection"))
  const old = await screen.findByRole("alertdialog", { name: "Delete the old webhook at GitHub" })
  expect(old).toHaveTextContent("https://panel.example/api/v1/webhooks/github/harbor-cafe-web")
  await userEvent.click(within(old).getByRole("button", { name: "Done" }))
  expect(router.refresh).toHaveBeenCalled()
})

it("needs neither a key nor a webhook once an app uses the connection", async () => {
  connect()
  stage.store.github.links.set("harbor-cafe:web", { repositoryId: 1, pushes: true, previews: false })
  stage.store.projects.find((p) => p.slug === "harbor-cafe")!.settings["git:web"].pushes = "connected"
  await openGit()
  expect(screen.queryByRole("region", { name: "Deploy on push" })).not.toBeInTheDocument()
  expect(button("Save")).toBeDisabled()
  await userEvent.click(screen.getByRole("checkbox", { name: "Make a preview of each other branch" }))
  await userEvent.click(button("Save"))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(client).toHaveBeenLastCalledWith(
    "/console/projects/harbor-cafe/github?env=production&app=web", { method: "PUT", body: { pushes: true, previews: true } },
  )
})

it("says why an app can't be read, and what came of its last push", async () => {
  connect()
  answers<AppOnGitHub>("/console/projects/harbor-cafe/github", {
    linked: true, problem: "The connection is gone.", note: "GitHub didn't answer.",
  })
  await openGit()
  expect(screen.getByText("The connection is gone.")).toBeInTheDocument()
  expect(screen.getByText("GitHub didn't answer.")).toBeInTheDocument()
  expect(button("Connect GitHub")).toBeInTheDocument()
})

it("says so when the plugin of an app's code is switched off", async () => {
  connect()
  stage.store.projects.find((p) => p.slug === "harbor-cafe")!.settings["git:web"].pushes = "connected"
  stage.store.off.add("github")
  await openGit()
  expect(screen.getByText(/read through a plugin that is switched off/)).toBeInTheDocument()
})

it("leaves Git settings alone while GitHub isn't set up", async () => {
  await openGit()
  expect(screen.queryByRole("heading", { name: "GitHub" })).not.toBeInTheDocument()
  expect(screen.getByRole("region", { name: "Deploy on push" })).toBeInTheDocument()
})

it("sends a platform admin to GitHub to set it up", async () => {
  await openAdmin("github")
  await userEvent.type(screen.getByLabelText(/Organization at GitHub/), " acme ")
  await userEvent.click(button("Set up GitHub"))
  expect(client).toHaveBeenCalledWith("/admin/github/setup", { method: "POST", body: { organization: "acme", replace: false } })
  expect(leave).toHaveBeenCalled()
})

it("asks before setting it up again", async () => {
  connect()
  answers<GitHubSetup>("/admin/github", { moved: true, broken: true, heardAt: null, teams: 2, apps: 1 })
  await openAdmin("github")
  expect(screen.getByText(/another address now/)).toBeInTheDocument()
  expect(screen.getByText(/doesn't take the panel's key/)).toBeInTheDocument()
  expect(screen.getByText("2 teams, 1 app")).toBeInTheDocument()
  await userEvent.click(button("Set up again…"))
  await userEvent.click(button("Set up again"))
  expect(leave).not.toHaveBeenCalled()
  const ask = await screen.findByRole("alertdialog")
  await userEvent.click(within(ask).getByRole("button", { name: "Set up again" }))
  await waitFor(() => expect(leave).toHaveBeenCalled())
  expect(client).toHaveBeenCalledWith("/admin/github/setup", { method: "POST", body: { organization: "", replace: true } })
})

it("says why it can't be set up here", async () => {
  answers<GitHubSetup>("/admin/github", { problem: "GitHub can't reach this panel." })
  await openAdmin("github")
  expect(screen.getByText("GitHub can't reach this panel.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Set up GitHub" })).not.toBeInTheDocument()
})
