import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { router } from "@/test/navigation"

import { NewProjectForm } from "./new-project-form"
import { AppRepositoryKey, RepositoryKeyPart } from "./repository-key"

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

const SECRET = "github.com/acme/private-shop"
const button = (name: string) => screen.getByRole("button", { name })
const sent = (method: string) =>
  api.mock.calls.filter(([, init]) => (init?.method ?? "GET") === method).map(([path]) => path)
const part = (repository: string, canChange = true) =>
  render(<><RepositoryKeyPart repository={repository} canChange={canChange} /><Toaster /></>)

/** A key in use, as after an earlier visit. */
async function inUse(repository: string) {
  await backend("/repositories/key", { method: "POST", body: { repository } })
  for (let n = 0; n < 2; n++) await backend("/repositories/check", { method: "POST", body: { repository } })
}

it("leads from a repository it can't read to a key, and deploys after the check", async () => {
  render(<NewProjectForm projects={[]} />)
  await userEvent.type(screen.getByLabelText("Git repository"), SECRET)
  await userEvent.clear(screen.getByLabelText("Branch to deploy"))
  await userEvent.type(screen.getByLabelText("Branch to deploy"), "live")
  await userEvent.click(button("Deploy"))
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The panel can't read this repository. Check the address. A private one needs a deploy key.",
  )
  expect(sent("POST")).toEqual(["/repositories/check"])
  // What was typed is still there.
  expect(screen.getByLabelText("Git repository")).toHaveValue(SECRET)
  expect(screen.getByLabelText("Branch to deploy")).toHaveValue("live")

  await userEvent.click(button("Use a private repository"))
  expect(await screen.findByText(/^ssh-ed25519 \S+ tetra github\.com\/acme\/private-shop$/)).toBeInTheDocument()
  // The button that was pressed is gone, so whoever uses a keyboard goes on from the key.
  expect(screen.getByRole("group", { name: "New deploy key" })).toHaveFocus()
  expect(button("Copy deploy key")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Add deploy key on GitHub" })).toHaveAttribute(
    "href", "https://github.com/acme/private-shop/settings/keys/new",
  )
  expect(screen.getByText(/Leave “Allow write access” off/)).toBeInTheDocument()

  await userEvent.click(button("Check access"))
  expect(await screen.findByText("This repository doesn't know the panel's key.")).toBeInTheDocument()
  await userEvent.click(button("Check access"))
  expect(await screen.findByText("The panel can read it.")).toBeInTheDocument()
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()

  await userEvent.click(button("Deploy"))
  await waitFor(() => expect(router.push).toHaveBeenCalledOnce())
  expect(api).toHaveBeenCalledWith("/console/projects", {
    method: "POST", body: { name: "private-shop", repository: SECRET, branch: "live" },
  })
})

it("deploys a public repository without a word about keys", async () => {
  render(<NewProjectForm projects={[]} />)
  await userEvent.type(screen.getByLabelText("Git repository"), "github.com/acme/open-shop")
  await userEvent.click(button("Deploy"))
  await waitFor(() => expect(router.push).toHaveBeenCalledOnce())
  expect(screen.queryByText(/deploy key/)).not.toBeInTheDocument()
})

it("asks for the key's place again when another repository is typed", async () => {
  render(<NewProjectForm projects={[]} />)
  await userEvent.type(screen.getByLabelText("Git repository"), SECRET)
  await userEvent.click(button("Deploy"))
  await screen.findByRole("button", { name: "Use a private repository" })
  await userEvent.type(screen.getByLabelText("Git repository"), "-two")
  expect(screen.queryByRole("button", { name: "Use a private repository" })).not.toBeInTheDocument()
})

it("asks for the SSH address of a private repository on another host", async () => {
  render(<NewProjectForm projects={[]} />)
  await userEvent.type(screen.getByLabelText("Git repository"), "https://git.example.com/acme/private-shop")
  await userEvent.click(button("Deploy"))
  expect(await screen.findByText(/Enter its SSH address/)).toBeInTheDocument()
  expect(router.push).not.toHaveBeenCalled()
})

it("checks a repository that was changed in the settings by itself", async () => {
  const { rerender } = render(<AppRepositoryKey repository="github.com/acme/shop" canChange />)
  await screen.findByText(/This repository has no deploy key/)
  expect(sent("POST")).toEqual([])
  rerender(<AppRepositoryKey repository={SECRET} canChange />)
  expect(await screen.findByText(/^The panel can't read this repository\./)).toBeInTheDocument()
  expect(sent("POST")).toEqual(["/repositories/check"])
  expect(button("Use a private repository")).toBeInTheDocument()
})

it("shows the section at once while a changed repository is checked, and says why a check failed", async () => {
  const { rerender } = render(<AppRepositoryKey repository="github.com/acme/shop" canChange />)
  await screen.findByText(/This repository has no deploy key/)
  let end: (error: Error) => void = () => {}
  api.mockImplementation((path: string, init) =>
    path === "/repositories/check" ? new Promise((_done, fail) => { end = fail }) : backend(path, init))
  rerender(<AppRepositoryKey repository={SECRET} canChange />)
  expect(await screen.findByRole("button", { name: "Working…" })).toBeDisabled()
  expect(screen.getByRole("heading", { name: "Private repository" })).toBeInTheDocument()
  end(new ApiError(503, { detail: "This server can't read private repositories yet." }))
  expect(await screen.findByText("This server can't read private repositories yet.")).toBeInTheDocument()
  expect(button("Check access")).toBeEnabled()
})

it("shows both fingerprints when Deploy finds another host, also after a key was made", async () => {
  const moved = "git@git.example.com:acme/moved.git"
  render(<NewProjectForm projects={[]} />)
  await userEvent.type(screen.getByLabelText("Git repository"), moved)
  await userEvent.click(button("Deploy"))
  await userEvent.click(await screen.findByRole("button", { name: "Use a private repository" }))
  await screen.findByRole("group", { name: "New deploy key" })
  // What was wrong before the key was made isn't wrong any more.
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  await userEvent.click(button("Deploy"))
  expect(await screen.findByRole("button", { name: "This is the right host" })).toBeInTheDocument()
})

it("knows the Git host by its address, not by the repository's name", async () => {
  await backend("/repositories/key", { method: "POST", body: { repository: "gitlab.com/acme/github.com-private" } })
  part("gitlab.com/acme/github.com-private")
  expect(await screen.findByRole("link", { name: "Add deploy key on GitLab" })).toBeInTheDocument()
})

it("claims nothing about a repository without a key", async () => {
  part("github.com/acme/shop")
  expect(await screen.findByText(/This repository has no deploy key/)).toBeInTheDocument()
  await userEvent.click(button("Check access"))
  expect(await screen.findByText("The panel can read it.")).toBeInTheDocument()
})

it("asks for the SSH address of another host", async () => {
  part("https://git.example.com/acme/shop")
  expect(await screen.findByText(/Enter its SSH address, such as git@git\.example\.com:acme\/shop\.git/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Use a private repository" })).not.toBeInTheDocument()
})

it("says that the old key works until the new one does", async () => {
  await inUse(SECRET)
  part(SECRET)
  expect(await screen.findByText(/Deploy key made on/)).toBeInTheDocument()
  const old = screen.getByText(/^SHA256:/).textContent
  await userEvent.click(button("Make a new key"))
  expect(await screen.findByText(/It takes the old one's place when a check passes with it/)).toBeInTheDocument()
  expect(screen.getByText(old!)).toBeInTheDocument()
  await userEvent.click(button("Check access"))
  // Not a success of the new key: nobody should remove the old one at the Git host now.
  expect(await screen.findByText(/^The panel can read it with the old key\./)).toHaveClass("text-status-warn")
  await userEvent.click(button("Check access"))
  await waitFor(() => expect(screen.queryByText(/takes the old one's place/)).not.toBeInTheDocument())
  expect(screen.queryByText(old!)).not.toBeInTheDocument()
})

it("shows both fingerprints of a changed host and asks before it accepts", async () => {
  const moved = "git@git.example.com:acme/moved.git"
  await backend("/repositories/key", { method: "POST", body: { repository: moved } })
  part(moved)
  await userEvent.click(await screen.findByRole("button", { name: "Check access" }))
  const alert = within(await screen.findByRole("alert"))
  expect(alert.getAllByText(/^SHA256:/)).toHaveLength(2)
  await userEvent.click(alert.getByRole("button", { name: "This is the right host" }))
  expect(sent("POST")).not.toContain("/repositories/host")
  const dialog = within(await screen.findByRole("alertdialog", { name: "Is this the right Git host?" }))
  await userEvent.click(dialog.getByRole("button", { name: "This is the right host" }))
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument())
  expect(sent("POST")).toContain("/repositories/host")
})

it("removes a key only after asking", async () => {
  await inUse(SECRET)
  part(SECRET)
  await userEvent.click(await screen.findByRole("button", { name: "Remove the key" }))
  expect(sent("DELETE")).toEqual([])
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove the key" }))
  expect(await screen.findByText(/This repository has no deploy key/)).toBeInTheDocument()
  expect(sent("DELETE")).toHaveLength(1)
})

it("lets a member copy and check, not change", async () => {
  await backend("/repositories/key", { method: "POST", body: { repository: SECRET } })
  part(SECRET, false)
  expect(await screen.findByRole("button", { name: "Copy deploy key" })).toBeInTheDocument()
  expect(button("Check access")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Make a new key" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Remove the key" })).not.toBeInTheDocument()
  expect(screen.getByText("Only team owners and admins can change this.")).toBeInTheDocument()
})
