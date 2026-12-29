import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import type { Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { ready } from "@/test/deployments"
import { app, buildFailed, database, now, project } from "@/test/services"

import { ProjectLine } from "./project-line"

const pages = [{ id: "databases.databases", kind: "database" } as unknown as Item]
const live = ready("abc", 0, { id: "d1", message: "New checkout", author: "Ana", liveAt: "2026-12-24T09:00:00Z" })
const said = (of: ProjectDetail) => {
  const { container, unmount } = render(<ProjectLine project={of} pages={pages} />)
  const text = container.textContent
  const links = screen.queryAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])
  unmount()
  return { text, links }
}
const staging = { id: "e2", slug: "staging", name: "Staging", kind: "staging" as const }

describe("the line under a project's name", () => {
  it("says what is live, since when and by whom", () => {
    expect(said(project([app(), database()], { live }))).toEqual({
      text: "Live. “New checkout”, since 24 Dec by Ana.", links: [["“New checkout”", "/projects/shop/apps/website/deployments?id=d1"]],
    })
  })

  it("cuts a long name and keeps the sentence whole", () => {
    const long = { ...live, message: "Show the delivery time of each order on the summary page 🚚", author: "a".repeat(60) }
    expect(said(project([app()], { live: long })).text)
      .toBe(`Live. “Show the delivery time of each order on the…”, since 24 Dec by ${"a".repeat(29)}….`)
  })

  it("leaves out what nobody knows", () => {
    const unnamed = { ...live, message: null, author: null, commit: "4cc08e1fa00" }
    expect(said(project([app()], { live: unnamed })).text).toBe("Live. 4cc08e1, since 24 Dec.")
    expect(said(project([app({ origin: "template" })], { live })).text).toBe("Live.")
    expect(said(project([app()])).text).toBe("Live.")
  })

  it("names the main app when there are more", () => {
    const worker = app({ id: "s3", name: "worker", ref: "worker" })
    const line = (more: Parameters<typeof app>[0]) => said(project([app(more), worker])).text
    expect(line({})).toBe("website is live.")
    expect(line({ state: "stopped" })).toBe("website is stopped.")
    expect(line({ state: "unknown" })).toBe("website can't be checked now.")
    expect(line({ state: "stopped", everRan: false, liveSince: null })).toBe("website isn't live yet.")
    expect(line({ busy: "restoring" })).toBe("website is being restored.")
    expect(line({ state: "stopped", crashing: true, problems: [now("Keeps crashing")] })).toBe("website keeps crashing.")
    expect(line({ busy: "deploying" })).toBe("website is live. A new version is on its way.")
    expect(line({ busy: "deploying", state: "stopped", liveSince: null })).toBe("Deploying the first version of website.")
  })

  it("says how one app is, in the words of the list", () => {
    const line = (more: Parameters<typeof app>[0]) => said(project([app(more)])).text
    expect(line({ state: "stopped" })).toBe("Stopped.")
    expect(line({ state: "unknown" })).toBe("Can't be checked now.")
    expect(line({ state: "stopped", everRan: false, liveSince: null })).toBe("Nothing is live yet.")
    expect(line({ busy: "restoring" })).toBe("Being restored.")
    expect(line({ state: "stopped", problems: [now("Stands still since its backup")] })).toBe("Stands still since its backup.")
  })

  it("doesn't call a preview stopped that was never live", () => {
    const first = { state: "stopped" as const, liveSince: null, problems: [buildFailed({ still: null })] }
    expect(said(project([app(first)])).text).toBe("Nothing is live yet. website: build failed")
    expect(said(project([app(first), app({ id: "s3", name: "worker", ref: "worker" })])).text).toBe("website isn't live yet. website: build failed")
  })

  it("says what keeps the main app from running in red, and leads to its place", () => {
    const crashes = { state: "stopped" as const, crashing: true, problems: [now("Keeps crashing")] }
    const logs = "/projects/shop/apps/website/logs"
    expect(said(project([app(crashes)]))).toEqual({ text: "Keeps crashing.", links: [["Keeps crashing", logs]] })
    expect(said(project([app({ state: "stopped", problems: [now("Stands still since its backup")] })])).links)
      .toEqual([["Stands still since its backup", logs]])
    expect(said(project([app(crashes), app({ id: "s3", name: "worker", ref: "worker" })])).links).toEqual([["website keeps crashing", logs]])
    render(<ProjectLine project={project([app(crashes)])} pages={pages} />)
    expect(screen.getByRole("link")).toHaveClass("text-status-err")
  })

  it("still says that it keeps crashing while a new version is on its way", () => {
    expect(said(project([app({ busy: "deploying", state: "stopped", crashing: true })])).text).toBe("Keeps crashing. A new version is on its way.")
  })

  it("underlines its links, which stand inside a sentence", () => {
    for (const of of [project([app()], { live }), project([app({ busy: "deploying" })])]) {
      const { unmount } = render(<ProjectLine project={of} pages={pages} />)
      expect(screen.getByRole("link")).toHaveClass("underline")
      unmount()
    }
  })

  it("leads to the deployment that is on its way", () => {
    expect(said(project([app({ busy: "deploying" })]))).toEqual({
      text: "Live. A new version is on its way.", links: [["A new version is on its way", "/projects/shop/apps/website/deployments"]],
    })
    expect(said(project([app({ busy: "deploying", state: "stopped", liveSince: null })])).text).toBe("Deploying the first version.")
    expect(said(project([app({ busy: "deploying", state: "stopped" })])).text).toBe("Stopped. A new version is on its way.")
  })

  it("doesn't say live where visitors don't come", () => {
    expect(said(project([app()], { environment: staging, live }))).toEqual({
      text: "Runs. “New checkout”, since 24 Dec by Ana.",
      links: [["“New checkout”", "/projects/shop/apps/website/deployments?env=staging&id=d1"]],
    })
  })

  it("tells one problem, and leads to its place", () => {
    const worker = app({ id: "s3", name: "worker", ref: "worker" })
    const last = (...services: Parameters<typeof project>[0]) => said(project(services)).links.at(-1)
    expect(last(app(), { ...worker, problems: [buildFailed()] }))
      .toEqual(["worker: build failed", "/projects/shop/apps/worker/deployments?id=d9"])
    expect(last(app(), { ...worker, state: "stopped", problems: [now("Keeps crashing")] }))
      .toEqual(["worker: keeps crashing", "/projects/shop/apps/worker/logs"])
    expect(last(app(), database({ state: "stopped", problems: [now("Keeps crashing")] })))
      .toEqual(["main-db: keeps crashing", "/projects/shop/databases/db-1"])
    expect(last(app({ problems: [buildFailed()] }))).toEqual(["website: build failed", "/projects/shop/apps/website/deployments?id=d9"])
  })

  it("counts more, and leads to the list", () => {
    const broken = database({ state: "stopped", problems: [now("Keeps crashing")] })
    expect(said(project([app({ problems: [buildFailed()] }), broken])).links.at(-1)).toEqual(["2 problems", "/projects/shop/overview?view=list"])
    // What the line says already isn't counted once more.
    expect(said(project([app({ state: "stopped", problems: [now("Keeps crashing")] }), broken])).links)
      .toEqual([["Keeps crashing", "/projects/shop/apps/website/logs"], ["main-db: keeps crashing", "/projects/shop/databases/db-1"]])
  })

  it("has something to say without an app", () => {
    expect(said(project([]))).toEqual({ text: "No app here yet.", links: [] })
    expect(said(project([database({ state: "stopped", problems: [now("Keeps crashing")] })])).text)
      .toBe("No app here yet. main-db: keeps crashing")
  })

  it("has the dot of the main app", () => {
    const dot = (...services: Parameters<typeof project>[0]) => {
      const { container, unmount } = render(<ProjectLine project={project(services)} pages={pages} />)
      const { className } = container.querySelector("[aria-hidden]")!
      unmount()
      return className.match(/bg-(status-ok|status-err|primary|muted)/)?.[1]
    }
    const broken = database({ state: "stopped", problems: [now("Keeps crashing")] })
    expect(dot(app(), broken)).toBe("status-ok")
    expect(dot(app({ problems: [buildFailed()] }))).toBe("status-err")
    expect(dot(app({ busy: "deploying" }))).toBe("primary")
    expect(dot(broken)).toBe("muted")
  })
})
