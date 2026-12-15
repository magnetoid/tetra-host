import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { renderServer } from "@/test/render-server"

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

async function open(project: string, search: Record<string, string> = {}) {
  const page = await TabPage({ params: Promise.resolve({ project, tab: "variables" }), searchParams: Promise.resolve(search) })
  return renderServer(<>{page}<Toaster /></>)
}
const rows = () =>
  within(screen.getByRole("list", { name: "Variables" })).getAllByRole("listitem").map((l) => l.textContent!.replace(/EditDelete$/, ""))
const sent = () => api.mock.calls.map(([path, init]) => [init.method, path, init.body])
const PATH = "/console/projects/harbor-cafe/variables"
const QUERY = "?env=production&app=web"

it("lists them without showing a secret", async () => {
  await open("harbor-cafe")
  expect(rows()).toEqual(["DATABASE_URL${{database.url}}", "MAIL_PASSWORDSecret, not shown", "SITE_NAMEHarbor Cafe"])
})

it("adds one, with a service picked from the list", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Add variable" }))
  await userEvent.type(screen.getByLabelText("Name"), "2ND")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("don't start with a digit")
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "SITE_NAME")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("There is already a variable named SITE_NAME.")
  expect(api).not.toHaveBeenCalled()
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "DB_HOST")
  await userEvent.click(screen.getByRole("button", { name: "Use a service" }))
  await userEvent.click(await screen.findByRole("menuitem", { name: "database host" }))
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(rows()).toContain("DB_HOST${{database.host}}"))
  expect(sent()).toEqual([
    ["PUT", PATH + QUERY, { variables: [{ key: "DB_HOST", value: "${{database.host}}", secret: false }] }],
  ])
  expect(screen.getByText("DB_HOST is saved. It counts from the next deployment.")).toBeInTheDocument()
  expect(screen.queryByLabelText("Name")).not.toBeInTheDocument()
})

it("replaces a secret without ever showing the old one", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Edit MAIL_PASSWORD" }))
  expect(screen.getByLabelText("New value")).toHaveValue("")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Type the new value.")
  await userEvent.type(screen.getByLabelText("New value"), "changed")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(screen.queryByLabelText("New value")).not.toBeInTheDocument())
  expect(sent()[0][2]).toEqual({ variables: [{ key: "MAIL_PASSWORD", value: "changed", secret: true }] })
  expect(rows()).toContain("MAIL_PASSWORDSecret, not shown")
})

it("takes many at once, as secrets unless told otherwise", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Paste many" }))
  const box = screen.getByLabelText("Paste your .env file")
  await userEvent.click(box)
  await userEvent.paste("A=1\nnonsense")
  await userEvent.click(screen.getByRole("button", { name: "Save all" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Line 2 has no = in it.")
  await userEvent.clear(box)
  await userEvent.paste("A=1\nSITE_NAME=Other")
  await userEvent.click(screen.getByRole("button", { name: "Save all" }))
  await waitFor(() => expect(rows()).toEqual([
    "ASecret, not shown", "DATABASE_URL${{database.url}}", "MAIL_PASSWORDSecret, not shown", "SITE_NAMESecret, not shown",
  ]))
})

it("asks before deleting one, and keeps what was typed when saving fails", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Delete SITE_NAME" }))
  await userEvent.click(within(screen.getByRole("alertdialog", { name: "Delete SITE_NAME?" })).getByRole("button", { name: "Delete" }))
  await waitFor(() => expect(rows()).toHaveLength(2))
  expect(sent()).toEqual([["DELETE", `${PATH}/SITE_NAME${QUERY}`, undefined]])
  api.mockRejectedValue(new Error("offline"))
  await userEvent.click(screen.getByRole("button", { name: "Edit DATABASE_URL" }))
  await userEvent.type(screen.getByLabelText("Value"), "x")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The server didn't answer.")
  expect(screen.getByLabelText("Value")).toHaveValue("${{database.url}}x")
})

it("only shows them in a preview, and not at all for an imported app", async () => {
  const { unmount } = await open("harbor-cafe", { env: "new-menu" })
  expect(rows()).toHaveLength(3)
  expect(screen.getByText(/A preview uses the variables of its app/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Edit|Add|Paste/ })).not.toBeInTheDocument()
  unmount()
  await open("old-journal")
  expect(screen.getByText(/can't be changed here yet/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Add variable" })).not.toBeInTheDocument()
})
