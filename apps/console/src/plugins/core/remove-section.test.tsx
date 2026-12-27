import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import { setStage, stage } from "@/test/admin"
import { appSettings } from "@/test/app-pages"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
  stage.role = "owner"
})

const open = async (project: string, search: Record<string, string> = {}) =>
  renderServer(<>{await appSettings(project, "remove", search)}<Toaster /></>)
const button = () => screen.queryByRole("button", { name: /^Remove/ })
const dialog = () => within(screen.getByRole("alertdialog"))

it("asks for the name, then opens the project", async () => {
  await open("atlas-docs", { env: "staging" })
  await userEvent.click(button()!)
  expect(dialog().getByRole("checkbox", { name: "Also delete its data" })).not.toBeChecked()
  expect(dialog().getByText("Files in its volumes stay on the server and are listed on Overview.")).toBeInTheDocument()
  const remove = dialog().getByRole("button", { name: "Remove" })
  expect(remove).toBeDisabled()
  await userEvent.type(dialog().getByLabelText("Type web to confirm"), "web")
  await userEvent.click(remove)
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/projects/atlas-docs/overview?env=staging"))
  expect(client.mock.calls).toEqual([
    [expect.stringMatching(/^\/console\/projects\/atlas-docs\/services\/[^/]+\?confirm=web&env=staging$/), { method: "DELETE" }],
  ])
  expect(await screen.findByText("web is removed.")).toBeInTheDocument()
})

it("offers to delete the data of an app that keeps it otherwise", async () => {
  await open("old-journal")
  await userEvent.click(button()!)
  await userEvent.click(dialog().getByRole("checkbox", { name: "Also delete its data" }))
  await userEvent.type(dialog().getByLabelText("Type web to confirm"), "web")
  await userEvent.click(dialog().getByRole("button", { name: "Remove" }))
  await waitFor(() => expect(client).toHaveBeenCalledWith(expect.stringMatching(/&data=true$/), { method: "DELETE" }))
})

it("stays when it is refused, and says why", async () => {
  await open("old-journal")
  stage.refused = "/console"
  await userEvent.click(button()!)
  await userEvent.type(dialog().getByLabelText("Type web to confirm"), "web")
  await userEvent.click(dialog().getByRole("button", { name: "Remove" }))
  expect(await screen.findByText("Down")).toBeInTheDocument()
  expect(router.push).not.toHaveBeenCalled()
  expect(button()).toBeEnabled()
})

it("isn't for members, nor for a preview", async () => {
  const { unmount } = await open("harbor-cafe", { env: "new-menu" })
  expect(screen.getByText("A preview is removed when its branch is deleted, or together with its app.")).toBeInTheDocument()
  expect(button()).not.toBeInTheDocument()
  unmount()
  stage.role = "member"
  await open("old-journal")
  expect(screen.getByText("Only owners and admins can remove an app.")).toBeInTheDocument()
  expect(button()).not.toBeInTheDocument()
})
