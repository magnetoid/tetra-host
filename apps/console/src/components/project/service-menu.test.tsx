import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Service } from "@/contract/projects"
import { router } from "@/test/navigation"
import { app, database } from "@/test/services"

import { ServiceActions, ServiceMenu } from "./service-menu"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => {
  vi.clearAllMocks()
  api.mockResolvedValue({ ok: true })
})

const owner = { preview: false, mayChange: true, databases: true, mayDeploy: true }
const member = { ...owner, mayChange: false }
const items = () => screen.getAllByRole("menuitem")
const item = (name: string) => screen.getByRole("menuitem", { name })
async function menu(service: Service, rights = owner) {
  render(<><ServiceMenu project="shop" env="staging" service={service} rights={rights} /><Toaster /></>)
  await userEvent.click(screen.getByRole("button", { name: `Actions for ${service.name}` }))
}
const question = () => within(screen.getByRole("alertdialog"))

describe("the menu", () => {
  it("restarts an app from Git, and says what that is", async () => {
    await menu(app())
    expect(item("Restart")).toHaveAccessibleDescription("The same version with the variables it has. Takes a few seconds")
    expect(item("Deploy")).toHaveAccessibleDescription("Builds the newest code")
    await userEvent.click(item("Restart"))
    expect(api).toHaveBeenCalledWith("/apps/website/restart", { method: "POST" })
    expect(await screen.findByText("website is restarted.")).toBeInTheDocument()
    expect(router.refresh).toHaveBeenCalled()
  })

  it("starts one that is stopped without a question", async () => {
    await menu(app({ state: "stopped" }))
    expect(item("Start")).toHaveAccessibleDescription("The same version with the variables it had")
    await userEvent.click(item("Start"))
    expect(api).toHaveBeenCalledWith("/apps/website/start", { method: "POST" })
  })

  it.each<[string, Service, string]>([
    ["an app from Git", app(), "Nobody can open it until it is started again. The next deployment or rollback starts it too."],
    ["any other app", app({ origin: "template" }), "Nobody can open it until it is started again."],
    ["a database", database(), "Apps that use it stop working until it is started again."],
  ])("asks before it stops %s", async (_, service, text) => {
    await menu(service)
    await userEvent.click(item("Stop"))
    expect(api).not.toHaveBeenCalled()
    expect(screen.getByRole("alertdialog", { name: `Stop ${service.name}?` })).toHaveAccessibleDescription(text)
    await userEvent.click(question().getByRole("button", { name: "Cancel" }))
    expect(api).not.toHaveBeenCalled()
    cleanup()
    await menu(service)
    await userEvent.click(item("Stop"))
    await userEvent.click(question().getByRole("button", { name: "Stop" }))
    expect(api).toHaveBeenCalledWith(service.kind === "app" ? "/apps/website/stop" : "/databases/db-1/stop", { method: "POST" })
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
  })

  it("waits for a deployment, and leads to it while it can be cancelled", async () => {
    await menu(app({ busy: "deploying", deploying: true, coming: { deployment: "d7", canCancel: true } }))
    for (const name of ["Restart", "Stop"]) expect(item(name)).toHaveAttribute("aria-disabled", "true")
    expect(screen.getByText("Off until its deployment has ended.")).toBeInTheDocument()
    expect(item("See or cancel the deployment")).toHaveAttribute("href", "/projects/shop/apps/website/deployments?env=staging&id=d7")
    cleanup()
    await menu(app({ busy: "deploying", deploying: true, coming: { deployment: "d7", canCancel: false } }))
    expect(item("See the deployment")).toBeInTheDocument()
  })

  it("says to people who can't see it why some are off", async () => {
    render(<ServiceMenu project="shop" env="production" service={database({ busy: "starting", state: "unknown" })} rights={owner} />)
    act(() => screen.getByRole("button", { name: "Actions for main-db" }).focus())
    await userEvent.keyboard("{Enter}")
    await waitFor(() => expect(item("Restart")).toHaveFocus())
    expect(item("Restart")).toHaveAttribute("aria-disabled", "true")
    expect(item("Restart")).toHaveAccessibleDescription("Off until it has started. Takes a few seconds")
    await userEvent.keyboard("{ArrowDown}")
    expect(item("Stop")).toHaveFocus()
    expect(item("Stop")).toHaveAccessibleDescription("Off until it has started.")
    for (const name of ["Restart", "Stop", "Start"]) {
      act(() => item(name).focus())
      await userEvent.keyboard("{Enter}")
      await userEvent.click(item(name))
    }
    expect(api).not.toHaveBeenCalled()
    expect(screen.queryByRole("alertdialog")).toBeNull()
  })

  it("names each by what can be read on it", async () => {
    await menu(app())
    for (const name of ["Deploy", "Restart", "Stop", "Remove"]) {
      expect(item(name)).toHaveAccessibleName(name)
      // Another name than the words on it is one that people who speak to their computer can't guess.
      for (const attribute of ["aria-label", "aria-labelledby"]) expect(item(name)).not.toHaveAttribute(attribute)
    }
  })

  it("has only Deploy for a member, and isn't there when nothing is left", async () => {
    await menu(app(), member)
    expect(items().map((i) => i.textContent)).toEqual(["DeployBuilds the newest code"])
    cleanup()
    render(<ServiceMenu project="shop" env="production" service={database()} rights={member} />)
    expect(screen.queryByRole("button")).toBeNull()
  })
})

describe("on the app's page", () => {
  const show = (service: Service, rights = owner) =>
    render(<><ServiceActions project="shop" env="production" service={service} rights={rights} /><Toaster /></>)

  it("one from Git has Deploy, with the rest beside it", async () => {
    show(app())
    expect(screen.getByRole("button", { name: "Deploy" })).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Actions for website" }))
    expect([item("Restart"), item("Stop")]).toEqual(items())
  })

  it("any other has Restart, or Start when it is stopped", async () => {
    show(app({ origin: "template" }))
    await userEvent.click(screen.getByRole("button", { name: "Restart" }))
    expect(api).toHaveBeenCalledWith("/apps/website/restart", { method: "POST" })
    cleanup()
    show(app({ origin: "template", state: "stopped" }))
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Start"])
  })

  it("has only Deploy when it was never live, and for a member", () => {
    for (const [service, rights] of [[app({ everRan: false, state: "stopped" }), owner], [app(), member]] as const) {
      show(service, rights)
      expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Deploy"])
      cleanup()
    }
  })

  it("can't be pressed while something else is done with it", () => {
    show(app({ origin: "template", busy: "restoring" }))
    expect(screen.getByRole("button", { name: "Restart" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Restart" })).toHaveAttribute("title", "Off until its data is restored.")
  })
})
