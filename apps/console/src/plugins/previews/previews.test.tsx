import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import type { ComponentType } from "react"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import { MANIFESTS } from "@/sample/manifests"

import { screens } from "./index"

const manifest = MANIFESTS.find((m) => m.key === "previews")!
const all = Object.values(screens).flatMap((place) => Object.entries(place)) as [string, ComponentType][]
const labels = Object.fromEntries(Object.values(manifest.contributes).flat().map(({ id, label }) => [id, label]))
const fetch = vi.fn()

beforeEach(() => {
  fetch.mockClear()
  vi.stubGlobal("fetch", fetch)
})

function open(id: string) {
  const Screen = Object.fromEntries(all)[`previews.${id}`]
  render(<><Screen /><Toaster /></>)
}
const click = (name: string | RegExp, at: Pick<typeof screen, "getByRole"> = screen) => userEvent.click(at.getByRole("button", { name }))

it("is off at first, and only for platform admins", () => {
  expect(manifest).toMatchObject({ starts_off: true, audience: "platform_admin" })
})

it.each(all)("%s says that it is only a preview, and asks the panel for nothing", async (id, Screen) => {
  render(<><Screen /><Toaster /></>)
  expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(labels[id].replace(/ \(preview\)$/, ""))
  expect(labels[id]).toMatch(/ \(preview\)$/)
  expect(screen.getByLabelText("Preview")).toHaveTextContent("nothing is saved and nothing changes")
  // Every button and switch that is there from the start. Some open a window, which is closed again.
  const names = screen.getAllByRole("button").map((button) => button.getAttribute("aria-label") ?? button.textContent!)
  for (const name of names) {
    const [button] = screen.queryAllByRole("button", { name })
    if (button) await userEvent.click(button)
    const box = screen.queryByRole("dialog") ?? screen.queryByRole("alertdialog")
    if (box) expect(box, name).toHaveTextContent(/Preview.*Nothing is saved or sent\./)
    await userEvent.keyboard("{Escape}")
  }
  for (const one of screen.queryAllByRole("switch")) await userEvent.click(one)
  expect(screen.getByRole("heading", { level: 2 })).toBeInTheDocument()
  expect(fetch).not.toHaveBeenCalled()
})

it("gives a person projects only where the role has some", async () => {
  open("access")
  await click(/, projects of Ada Lind$/)
  const box = screen.getByRole("dialog", { name: "Projects of Ada Lind" })
  await userEvent.click(within(box).getByRole("checkbox", { name: "Field Notes" }))
  await click("Choose", within(box))
  expect(screen.getByRole("button", { name: "Harbor Cafe, projects of Ada Lind" })).toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText("Role of Ada Lind"), "Billing")
  expect(screen.queryByRole("button", { name: /projects of Ada Lind/ })).not.toBeInTheDocument()
})

it("moves an app to the other server, and says that it didn't", async () => {
  open("servers")
  await click("Move Field Notes, web")
  await click("Move it")
  expect(screen.getByText("On falcon, 154 MB of data")).toBeInTheDocument()
  expect(await screen.findByText("Only a preview: the app didn't move.")).toBeInTheDocument()
})

it("answers what waits for a yes", async () => {
  open("approvals")
  await click("Approve New checkout page")
  await click("Decline Newer version of the image library")
  expect(screen.getByText("Nothing is waiting.")).toBeInTheDocument()
  expect(within(screen.getByRole("list", { name: "Answered" })).getAllByRole("listitem")).toHaveLength(4)
})

it("opens folders and goes back", async () => {
  open("wordpress")
  await click("wp-content")
  await click("uploads")
  expect(screen.getByRole("heading", { name: "Files" })).toHaveFocus()
  expect(screen.getByText("menu-spring.jpg")).toBeInTheDocument()
  await click("Site")
  expect(screen.getByText("wp-config.php")).toBeInTheDocument()
})

it("says that a device is still signed in, and keeps the keyboard in its list", async () => {
  open("sign-in")
  await click("Sign out Jon Park, Chrome on Windows")
  expect(await screen.findByText("Only a preview: that device is still signed in.")).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Signed-in devices" })).toHaveFocus()
})

it("needs two people where the rule says so", async () => {
  open("approvals")
  await userEvent.click(screen.getByRole("radio", { name: "Two of them" }))
  await click("Approve New checkout page")
  expect(screen.getByText("1 of 2 said yes")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Approve New checkout page" })).not.toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Waiting for a yes (2)" })).toHaveFocus()
})

it("names the moment that a database goes back to", async () => {
  open("recovery")
  await userEvent.selectOptions(screen.getByLabelText("Day"), "2 days ago")
  await click("Bring it back")
  expect(screen.getByRole("alertdialog")).toHaveTextContent("what was in it 2 days ago at 14:32")
})

it("doesn't call another address checked", async () => {
  open("branding")
  await userEvent.type(screen.getByLabelText("Address of the panel"), "x")
  expect(screen.getAllByText("Not checked")).toHaveLength(2)
})
