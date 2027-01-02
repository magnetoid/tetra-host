import { act, cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Deployment } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { appTab } from "@/test/app-pages"
import { now, ready } from "@/test/deployments"
import { place, router } from "@/test/navigation"
import { renderServer, settled } from "@/test/render-server"

import { DeploymentDetail } from "./deployment-detail"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTimeAsync(ms) })
const wait = (seconds: number) => act(() => vi.advanceTimersByTimeAsync(seconds * 1000))

beforeEach(() => {
  vi.useFakeTimers({ now })
  // Testing Library only moves a fake clock along when it finds Jest.
  vi.stubGlobal("jest", { advanceTimersByTime: (ms: number) => vi.advanceTimersByTime(ms) })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  cleanup()
  Object.assign(place, { pathname: "/projects", search: "" })
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

async function open(project: string, search: Record<string, string> = {}) {
  const page = await appTab(project, "deployments", search)
  return renderServer(<>{page}<Toaster /></>)
}
const list = () => within(screen.getByRole("list", { name: "Deployments" }))
const detail = () => within(screen.getByRole("region", { name: "Chosen deployment" }))
const steps = () => within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem").map((l) => l.textContent)
const start = (project: string, body: object = {}) =>
  backend<Deployment>(`/console/projects/${project}/deploy`, { method: "POST", body })
const reads = () => api.mock.calls.filter(([, init]) => !init?.method).length

describe("list", () => {
  it("is newest first, with the state in words", async () => {
    await open("harbor-cafe")
    expect(list().getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Christmas opening hoursLive since 13 Dec",
      "Allergy labels on the menuDeployed 9 Dec",
      "New photos, smaller filesDeployed 2 Dec",
      "Try new photosFailed 1 Dec",
      "Book a table onlineDeployed 26 Nov",
      "Opening hours on every pageDeployed 18 Nov",
      "First versionDeployed 7 Nov",
    ])
    expect(list().getByRole("link", { current: true })).toHaveTextContent("Christmas opening hours")
  })

  it("has a green dot at the version that is live, and a blue one at what is under way", async () => {
    const dots = () => list().getAllByRole("link").map((l) => l.querySelector("[aria-hidden]")!.className.match(/bg-[a-z-]+/)![0])
    await open("harbor-cafe")
    expect(dots().slice(0, 4)).toEqual(["bg-status-ok", "bg-muted-foreground", "bg-muted-foreground", "bg-status-err"])
    cleanup()
    await start("harbor-cafe")
    await open("harbor-cafe")
    expect(dots().slice(0, 2)).toEqual(["bg-primary", "bg-status-ok"])
  })

  it("names rollbacks and versions that came from a preview", async () => {
    const path = "/console/projects/harbor-cafe"
    const all = await backend<Deployment[]>(`${path}/deployments?env=production&app=web`)
    await backend(`${path}/deployments/${all[1].id}/rollback`, { method: "POST" })
    await wait(10)
    await backend(`${path}/make-live`, { method: "POST", body: { env: "new-menu" } })
    await wait(20)
    await open("harbor-cafe")
    const texts = list().getAllByRole("link").map((l) => l.textContent)
    expect(texts[0]).toBe("Menu as a list with pricesFrom a preview, live since 15 Dec")
    expect(texts[1]).toBe("Allergy labels on the menuRollback, 15 Dec")
  })

  it("links each entry", async () => {
    await open("atlas-docs", { env: "staging", app: "api" })
    expect(list().getByRole("link")).toHaveAttribute(
      "href", expect.stringMatching(/^\/projects\/atlas-docs\/apps\/api\/deployments\?env=staging&id=d\d+$/),
    )
  })

  it("keeps up with a deployment that isn't the chosen one", async () => {
    const [old] = await backend<Deployment[]>("/console/projects/harbor-cafe/deployments?env=production&app=web")
    await start("harbor-cafe")
    await open("harbor-cafe", { id: old.id })
    expect(list().getAllByRole("link")[0]).toHaveTextContent("Deploying now")
    await wait(4)
    expect(router.refresh).toHaveBeenCalled()
  })

  it("stays current", async () => {
    await open("harbor-cafe")
    await wait(29)
    expect(router.refresh).not.toHaveBeenCalled()
    await wait(1)
    expect(router.refresh).toHaveBeenCalledTimes(1)
  })

  it("stays at the deployment that is read when a newer one starts", async () => {
    Object.assign(place, { pathname: "/projects/harbor-cafe/apps/web/deployments", search: "env=production" })
    const [read] = await backend<Deployment[]>("/console/projects/harbor-cafe/deployments?env=production&app=web")
    await open("harbor-cafe")
    const address = `/projects/harbor-cafe/apps/web/deployments?env=production&id=${read.id}`
    expect(router.replace).toHaveBeenCalledExactlyOnceWith(address, { scroll: false })
    // The tab leads to the address without it again, and the same deployment is still the newest.
    cleanup()
    place.search = `env=production&id=${read.id}`
    vi.mocked(router.replace).mockClear()
    const { rerender } = await open("harbor-cafe")
    expect(router.replace).not.toHaveBeenCalled()
    place.search = "env=production"
    rerender(await settled(<>{await appTab("harbor-cafe", "deployments", {})}<Toaster /></>))
    expect(router.replace).toHaveBeenCalledExactlyOnceWith(address, { scroll: false })
  })
})

describe("steps and log", () => {
  it("shows what each step took", async () => {
    await open("harbor-cafe")
    expect(steps()).toEqual(["Get code3 seconds", "Build41 seconds", "Health check4 seconds", "Go liveunder 1 second"])
    expect(detail().getByText("main branch, commit 30fa97b, by Sam Reed")).toBeInTheDocument()
  })

  it("puts each line under its step", async () => {
    await open("harbor-cafe")
    const log = screen.getByRole("region", { name: "Build log" }).textContent!
    const order = ["Get code, 3 seconds", "Got 412 files", "Build, 41 seconds", "Image saved", "Health check, 4 seconds", "Go live"]
    const places = order.map((words) => log.indexOf(words))
    expect(places).not.toContain(-1)
    expect(places).toEqual(places.toSorted((a, b) => a - b))
  })

  it("follows a deployment until it is live, then stops asking", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    await wait(3)
    expect(steps()).toEqual(["Get code2 seconds", "BuildRunning", "Health checkWaiting", "Go liveWaiting"])
    expect(screen.getByRole("status")).toHaveTextContent("Deploying now")
    await wait(8)
    expect(screen.getByRole("status")).toHaveTextContent("Live since 15 Dec")
    expect(screen.getByRole("region", { name: "Build log" })).toHaveTextContent(/Live$/)
    expect(router.refresh).toHaveBeenCalledTimes(1)
    const before = reads()
    await wait(5)
    expect(reads()).toBe(before)
  })

  it("follows new lines unless the person has scrolled up", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    const log = screen.getByRole("region", { name: "Build log" })
    Object.defineProperties(log, {
      scrollHeight: { get: () => log.querySelectorAll("[data-line]").length * 100 },
      clientHeight: { value: 100 },
    })
    await wait(3)
    expect(log.scrollTop).toBe(log.scrollHeight)
    log.scrollTop = 0
    log.dispatchEvent(new Event("scroll", { bubbles: true }))
    await wait(6)
    expect(log.scrollTop).toBe(0)
  })

  it("says when the connection is lost and keeps trying", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    api.mockRejectedValue(new TypeError("Failed to fetch"))
    await wait(2)
    expect(screen.getByText("Connection lost. Trying again.")).toBeInTheDocument()
    api.mockImplementation(backend)
    await wait(1.5)
    expect(screen.queryByText("Connection lost. Trying again.")).not.toBeInTheDocument()
    await wait(8)
    expect(screen.getByRole("status")).toHaveTextContent("Live since")
  })

  it("says when the deployment is gone, and stops asking", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    api.mockRejectedValue(new ApiError(404, { detail: "Deployment not found." }))
    await wait(2)
    expect(screen.getByText(/This deployment no longer exists/)).toBeInTheDocument()
    expect(screen.queryByText("Connection lost. Trying again.")).not.toBeInTheDocument()
    const before = reads()
    await wait(5)
    expect(reads()).toBe(before)
  })

  it("opens the newest when the one in the address doesn't exist", async () => {
    await open("harbor-cafe", { id: "d999" })
    expect(list().getByRole("link", { current: true })).toHaveTextContent("Christmas opening hours")
  })

  it("doesn't promise the old version when the failure came while it was being replaced", async () => {
    const d = { ...((await backend("/console/projects/field-notes/deployments")) as Deployment[])[0] }
    const whole = (await backend(`/console/projects/field-notes/deployments/${d.id}`)) as Deployment
    const steps = whole.steps.map((s) => ({ ...s, state: s.name === "live" ? ("failed" as const) : ("done" as const) }))
    render(
      <DeploymentDetail canDeploy origin="git" project="field-notes" env="production" deployment={{ ...whole, steps }} liveId="other" />,
    )
    expect(screen.getByText(/The old version may have stopped\. Open the site to check\./)).toBeInTheDocument()
    expect(screen.queryByText(/Visitors still see the old version/)).not.toBeInTheDocument()
  })

  it("says that a version which failed after it took over is what visitors see", async () => {
    const d = ((await backend("/console/projects/field-notes/deployments")) as Deployment[])[0]
    const whole = (await backend(`/console/projects/field-notes/deployments/${d.id}`)) as Deployment
    const failed = { ...whole, liveAt: now.toISOString() }
    render(<DeploymentDetail canDeploy origin="git" project="field-notes" env="production" deployment={failed} liveId={failed.id} />)
    expect(screen.getByText(/It stays up, so visitors see this version\./)).toBeInTheDocument()
    expect(screen.queryByText(/old version/)).not.toBeInTheDocument()
    expect(screen.getByRole("status")).toHaveTextContent("Failed 15 Dec, still live")
  })

  it("opens the log of a failure at the line that says why", async () => {
    const top = vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
      return this.dataset.line ? 1000 + Number(this.dataset.line) : 0
    })
    await open("field-notes")
    const log = screen.getByRole("region", { name: "Build log" })
    const line = screen.getByText("Error: Cannot find module 'csv-parse'").closest<HTMLElement>("[data-line]")!
    expect(log.scrollTop).toBe(1000 + Number(line.dataset.line))
    top.mockRestore()
  })

  it("puts the reason of a failure above the log", async () => {
    await open("field-notes")
    const reason = screen.getByText("The build stopped: a module is missing.")
    expect(detail().getByText(/Add csv-parse to package\.json, then push again\. Visitors still see the old version\./)).toBeInTheDocument()
    expect(steps()).toEqual(["Get code3 seconds", "BuildFailed", "Health checkNot reached", "Go liveNot reached"])
    expect(reason.compareDocumentPosition(screen.getByRole("region", { name: "Build log" }))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
  })
})

describe("actions", () => {
  it("cancels until the build is done", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    await user.dblClick(detail().getByRole("button", { name: "Cancel" }))
    expect(api.mock.calls.filter(([path]) => path.endsWith("/cancel"))).toHaveLength(1)
    expect(screen.getByRole("status")).toHaveTextContent("Cancelled 15 Dec")
    expect(detail().queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument()
    expect(detail().getByRole("button", { name: "Try again" })).toBeInTheDocument()
  })

  it("cancels one that waits for its turn too, which has no steps yet, but no rollback", async () => {
    const waiting = ready("next", 0, { status: "queued", liveAt: null, seconds: null })
    const show = (deployment: Deployment) =>
      render(<DeploymentDetail canDeploy origin="git" project="harbor-cafe" env="production" deployment={deployment} liveId="other" />)
    show(waiting)
    api.mockResolvedValueOnce({ ...waiting, status: "cancelled" })
    await user.click(detail().getByRole("button", { name: "Cancel" }))
    expect(api).toHaveBeenCalledWith("/console/projects/harbor-cafe/deployments/next/cancel", { method: "POST" })
    cleanup()
    show({ ...waiting, kind: "rollback" })
    expect(detail().queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument()
  })

  it("takes Cancel away once the new version is starting", async () => {
    const d = await start("harbor-cafe")
    await open("harbor-cafe", { id: d.id })
    await wait(9)
    expect(steps()[2]).toBe("Health checkRunning")
    expect(detail().queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument()
  })

  it("tries a failed one again, once for two quick clicks", async () => {
    await open("field-notes")
    let answer = () => {}
    api.mockImplementationOnce(async (path: string, init: object) => {
      await new Promise<void>((resolve) => (answer = resolve))
      return backend(path, init)
    })
    await user.dblClick(detail().getByRole("button", { name: "Try again" }))
    expect(detail().getByRole("button", { name: "Try again" })).toBeDisabled()
    await act(async () => answer())
    expect(api.mock.calls.filter(([path]) => path.endsWith("/deploy"))).toEqual([
      ["/console/projects/field-notes/deploy", { method: "POST", body: { env: "production", app: "web", commit: "f7714e0c2" } }],
    ])
    expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/field-notes\/apps\/web\/deployments\?id=d\d+$/))
  })

  it("tries the cancelled version again, not a newer one", async () => {
    const made = await backend<Deployment>("/console/projects/harbor-cafe/make-live", { method: "POST", body: { env: "new-menu" } })
    await backend(`/console/projects/harbor-cafe/deployments/${made.id}/cancel`, { method: "POST" })
    await wait(1)
    await open("harbor-cafe", { id: made.id })
    await user.click(detail().getByRole("button", { name: "Try again" }))
    const [newest] = await backend<Deployment[]>("/console/projects/harbor-cafe/deployments?env=production&app=web")
    expect(newest).toMatchObject({ message: "Menu as a list with prices", commit: made.commit })
    expect(newest.id).not.toBe(made.id)
  })

  it("rolls back only to a past version that is kept", async () => {
    const all = await backend<Deployment[]>("/console/projects/harbor-cafe/deployments?env=production&app=web")
    const { unmount } = await open("harbor-cafe")
    expect(detail().queryByRole("button", { name: /roll back/i })).not.toBeInTheDocument()
    unmount()
    const oldest = await open("harbor-cafe", { id: all.at(-1)!.id })
    expect(detail().queryByRole("button", { name: /roll back/i })).not.toBeInTheDocument()
    oldest.unmount()
    await open("harbor-cafe", { id: all[1].id })
    await user.click(detail().getByRole("button", { name: "Roll back to this version" }))
    expect(api.mock.calls[0][0]).toBe(`/console/projects/harbor-cafe/deployments/${all[1].id}/rollback`)
  })
})

it("says when nothing was deployed", async () => {
  const store = (globalThis as unknown as { __tetraSample: { projects: { slug: string; deployments: unknown[] }[] } }).__tetraSample
  store.projects.find((p) => p.slug === "field-notes")!.deployments = []
  await open("field-notes")
  expect(screen.getByText("Nothing deployed yet")).toBeInTheDocument()
  expect(screen.getAllByRole("button", { name: "Deploy" })).toHaveLength(2)
})

it("has only the import of an imported app, with nothing to deploy", async () => {
  await open("old-journal")
  expect(list().getAllByRole("link")).toHaveLength(1)
  expect(screen.getByRole("heading", { name: "Imported version" })).toBeInTheDocument()
  for (const name of ["Deploy", "Cancel", "Try again"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
})

it("falls back to the newest when the chosen one doesn't exist", async () => {
  await open("harbor-cafe", { id: "gone" })
  expect(detail().getByRole("heading", { name: "Christmas opening hours" })).toBeInTheDocument()
})
