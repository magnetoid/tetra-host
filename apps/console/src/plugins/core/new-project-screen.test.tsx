import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import NewPage from "@/app/(console)/new/[item]/page"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { NewProjectForm } from "./new-project-form"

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

const open = async (search: Record<string, string> = {}) =>
  renderServer(await NewPage({ params: Promise.resolve({ item: "project" }), searchParams: Promise.resolve(search) }))
const deploy = () => screen.getByRole("button", { name: "Deploy" })

it("makes a project named after the repository and opens its first deployment", async () => {
  await open()
  await userEvent.type(screen.getByLabelText("Git repository"), "https://github.com/acme/Corner-Shop.git")
  expect(screen.getByLabelText("Project name")).toHaveValue("Corner-Shop")
  await userEvent.dblClick(deploy())
  // Whether it can be read is asked first.
  await waitFor(() => expect(api).toHaveBeenCalledTimes(2))
  expect(api.mock.calls).toEqual([
    ["/repositories/check", { method: "POST", body: { repository: "https://github.com/acme/Corner-Shop.git" } }],
    ["/console/projects", {
      method: "POST", body: { name: "Corner-Shop", repository: "https://github.com/acme/Corner-Shop.git", branch: "main" },
    }],
  ])
  await waitFor(() =>
    expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/^\/projects\/corner-shop\/apps\/corner-shop\/deployments\?id=d\d+$/)),
  )
  expect(deploy()).toBeDisabled()
})

it("adds an app to the project and environment it was opened from", async () => {
  await open({ project: "atlas-docs", env: "staging" })
  expect(screen.getByRole("heading", { name: "App from Git" })).toBeInTheDocument()
  expect(screen.getByText("Goes to Atlas Docs, Staging.")).toBeInTheDocument()
  expect(screen.queryByLabelText("Add it to")).not.toBeInTheDocument()
  await userEvent.type(screen.getByLabelText("Git repository"), "github.com/acme/search")
  await userEvent.clear(screen.getByLabelText("App name"))
  await userEvent.type(screen.getByLabelText("App name"), "Finder")
  await userEvent.click(deploy())
  await waitFor(() => expect(api.mock.calls[1]).toEqual([
    "/console/projects/atlas-docs/apps?env=staging",
    { method: "POST", body: { name: "Finder", repository: "github.com/acme/search", branch: "main" } },
  ]))
  await waitFor(() =>
    expect(router.push).toHaveBeenCalledWith(expect.stringContaining("/projects/atlas-docs/apps/finder/deployments?env=staging&id=")),
  )
})

it("names the environment for visitors when its address isn't production", async () => {
  api.mockResolvedValueOnce({ readable: true }).mockResolvedValue({ slug: "atlas-docs", app: "search", deploymentId: "d1" })
  const environment = { id: "e-live", slug: "live", name: "Live", kind: "production" } as const
  await renderServer(<NewProjectForm projects={[{ slug: "atlas-docs", name: "Atlas Docs" }]} into="atlas-docs" environment={environment} />)
  await userEvent.type(screen.getByLabelText("Git repository"), "github.com/acme/search")
  await userEvent.click(deploy())
  await waitFor(() => expect(router.push).toHaveBeenCalled())
  expect(api.mock.calls[1][0]).toBe("/console/projects/atlas-docs/apps?env=live")
  expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/apps/search/deployments?env=live&id=d1")
})

it("says what is wrong and lets you try again", async () => {
  await open({ project: "gone" })
  expect(screen.getByLabelText("Add it to")).toHaveValue("")
  await userEvent.type(screen.getByLabelText("Git repository"), "shop")
  await userEvent.type(screen.getByLabelText("Project name"), "Harbor Cafe")
  await userEvent.click(deploy())
  expect(await screen.findByRole("alert")).toHaveTextContent("Enter the address of the repository")
  await userEvent.clear(screen.getByLabelText("Git repository"))
  await userEvent.type(screen.getByLabelText("Git repository"), "github.com/acme/shop")
  await userEvent.click(deploy())
  expect(await screen.findByText("A project named 'harbor-cafe' already exists.")).toBeInTheDocument()
  expect(deploy()).toBeEnabled()
  expect(router.push).not.toHaveBeenCalled()
})
