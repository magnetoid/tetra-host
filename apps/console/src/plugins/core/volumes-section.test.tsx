import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Volumes } from "@/contract/volumes"
import { resetSampleStore } from "@/lib/api-server"
import { appSettings } from "@/test/app-pages"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const seen = vi.hoisted(() => ({ change: null as null | object }))
const real = vi.hoisted(() => ({ api: null as null | ((path: string, init?: object) => Promise<unknown>) }))
vi.mock("@/lib/api-server", async (original) => {
  const actual = await original<typeof import("@/lib/api-server")>()
  real.api = actual.api
  return {
    ...actual,
    api: async (path: string, init?: object) => {
      const answer = await actual.api<object>(path, init)
      return seen.change && /\/volumes\?/.test(path) ? { ...answer, ...seen.change } : answer
    },
  }
})

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  seen.change = null
  resetSampleStore()
  api.mockImplementation((path: string, init?: object) => real.api!(path, init))
})
afterEach(() => vi.unstubAllEnvs())

let page: { unmount: () => void } | undefined
async function open(project: string, search: Record<string, string> = {}, change: Partial<Volumes> | null = null) {
  page?.unmount()
  seen.change = change
  page = await renderServer(<>{await appSettings(project, "volumes", search)}<Toaster /></>)
}
afterEach(() => void (page = undefined))

const row = (name: string) => within(screen.getByRole("listitem", { name }))
const button = (name: string) => screen.getByRole("button", { name })
const dialog = async () => within(await screen.findByRole("alertdialog"))
async function add(name: string, folder: string) {
  await userEvent.type(screen.getByLabelText("Name"), name)
  await userEvent.type(screen.getByLabelText("Folder in the app"), folder)
  await userEvent.click(button("Add volume"))
}

it("lists the folders an app from Git keeps, and what else its version has", async () => {
  await open("field-notes")
  expect(screen.getByRole("heading", { name: "Volumes" })).toBeInTheDocument()
  expect(row("uploads").getByText("/app/uploads")).toBeInTheDocument()
  expect(row("uploads").getByText("In use")).toBeInTheDocument()
  const rows = within(screen.getByRole("table", { name: "What else web has" })).getAllByRole("row").slice(1)
  expect(rows.map((r) => within(r).getAllByRole("cell").map((c) => c.textContent))).toEqual([
    ["/app/config.json", "A file from the server, read only", "app"],
  ])
  expect(screen.queryByRole("button", { name: "Deploy now" })).not.toBeInTheDocument()
})

it("says when an app keeps nothing", async () => {
  await open("harbor-cafe")
  expect(screen.getByText(/web keeps no folder yet\./)).toBeInTheDocument()
})

it("only shows those of an imported app", async () => {
  await open("old-journal")
  expect(within(screen.getByRole("table", { name: "Volumes of web" })).getByText("/var/www/storage")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Add volume" })).not.toBeInTheDocument()
})

it("adds one, which the next deploy brings", async () => {
  await open("harbor-cafe")
  expect(screen.getByText(/Files that are in the folder now come along/)).toBeInTheDocument()
  await add("uploads", "/app/uploads")
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(api).toHaveBeenCalledWith("/apps/harbor-cafe-web/volumes", { method: "POST", body: { name: "uploads", path: "/app/uploads" } })
  expect(screen.getByLabelText("Name")).toHaveValue("")
  await open("harbor-cafe")
  expect(row("uploads").getByText("From the next deploy")).toBeInTheDocument()
  await userEvent.click(button("Deploy now"))
  expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/deploy", { method: "POST", body: { env: "production", app: "web" } })
})

it("says beside the fields what the server refuses, and keeps what was typed", async () => {
  await open("field-notes")
  await add("more", "/app/uploads/big")
  const refusal = await screen.findByRole("alert")
  expect(refusal).toHaveTextContent("The volume 'uploads' already keeps /app/uploads. Choose another folder.")
  expect(screen.getByLabelText("Folder in the app")).toHaveAccessibleDescription(refusal.textContent!)
  expect(screen.getByLabelText("Name")).toHaveValue("more")
  expect(router.refresh).not.toHaveBeenCalled()
})

it("moves one to another folder", async () => {
  await open("field-notes")
  await userEvent.click(button("Change folder: uploads"))
  const asked = await dialog()
  const folder = asked.getByLabelText("Folder in the app")
  expect(folder).toHaveValue("/app/uploads")
  await userEvent.clear(folder)
  await userEvent.type(folder, "/etc/x")
  await userEvent.click(asked.getByRole("button", { name: "Change folder" }))
  expect(await asked.findByRole("alert")).toHaveTextContent("/etc belongs to the system. Choose a folder of the app.")
  await userEvent.clear(folder)
  await userEvent.type(folder, "/data")
  await userEvent.click(asked.getByRole("button", { name: "Change folder" }))
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument())
  await open("field-notes")
  expect(row("uploads").getByText("/data")).toBeInTheDocument()
  expect(row("uploads").getByText("From the next deploy")).toBeInTheDocument()
})

it("calls each button what is written on it, for who speaks to the computer", async () => {
  for (const attached of [true, false]) {
    const volume = { name: "uploads", path: "/app/uploads", attached, inUse: false, holdsFiles: true }
    await open("field-notes", {}, { volumes: [volume], mounts: [] })
    const buttons = row("uploads").getAllByRole("button")
    expect(buttons).toHaveLength(2)
    for (const b of buttons) expect(b).toHaveAccessibleName(`${b.textContent}${attached && b.textContent === "Detach" ? " " : ": "}uploads`)
  }
})

it("detaches after saying what that means, and attaches again", async () => {
  await open("field-notes")
  await userEvent.click(button("Detach uploads"))
  const asked = await dialog()
  expect(asked.getByText(/Its files stay\. It isn't backed up any more; its newest backup stays while the app exists\./)).toBeInTheDocument()
  await userEvent.click(asked.getByRole("button", { name: "Detach" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  await open("field-notes")
  expect(row("uploads").getByText("Not used by the app")).toBeInTheDocument()
  expect(row("uploads").getByText(/The running version has it until the next deploy/)).toBeInTheDocument()
  await userEvent.click(button("Attach again: uploads"))
  await waitFor(() => expect(router.refresh).toHaveBeenCalledTimes(2))
  await open("field-notes")
  expect(row("uploads").getByText("In use")).toBeInTheDocument()
})

it("deletes the files of a detached one only after its name was typed", async () => {
  const uploads = { name: "uploads", path: "/app/uploads", attached: false, inUse: false, holdsFiles: true }
  await open("field-notes", {}, { volumes: [uploads], mounts: [] })
  await userEvent.click(button("Delete its files: uploads"))
  const asked = await dialog()
  const confirm = asked.getByRole("button", { name: "Delete its files" })
  await userEvent.type(asked.getByLabelText("Type uploads to confirm"), "upload")
  expect(confirm).toBeDisabled()
  await userEvent.type(asked.getByLabelText("Type uploads to confirm"), "s")
  await userEvent.click(confirm)
  expect(api).toHaveBeenCalledWith("/apps/field-notes-web/volumes/uploads?confirm=uploads", { method: "DELETE" })
  // The sample's volume is still attached, so its server says no.
  expect(await screen.findByText("Detach the volume first.")).toBeInTheDocument()
})

it("doesn't claim to know what the server didn't say", async () => {
  await open("field-notes", {}, {
    volumes: [{ name: "uploads", path: "/app/uploads", attached: true, inUse: null, holdsFiles: null }], mounts: [],
  })
  expect(row("uploads").getByText("The server didn't say whether it is in use")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Deploy now" })).not.toBeInTheDocument()
})

it("shows a member no buttons", async () => {
  await open("field-notes", {}, { canChange: false })
  expect(row("uploads").getByText("In use")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /uploads|Add volume|Deploy now/ })).not.toBeInTheDocument()
  expect(screen.getByText("Only team owners and admins can change this.")).toBeInTheDocument()
})

it("says that a preview's are its own", async () => {
  await open("field-notes", {}, { canChange: false, preview: true })
  expect(screen.getByText(/A preview gets the volumes of its app, empty\. They go when the preview does\./)).toBeInTheDocument()
  expect(screen.queryByText("Only team owners and admins can change this.")).not.toBeInTheDocument()
})
