import type { Deployment } from "@/contract/projects"

export const now = new Date("2026-12-15T12:00:00Z")
export const daysAgo = (days: number) => new Date(now.getTime() - days * 24 * 60 * 60 * 1000).toISOString()

/** A version that went live so many days ago. */
export function ready(id: string, days: number, more: Partial<Deployment> = {}): Deployment {
  return {
    id, app: "web", kind: "deployment", status: "ready", message: `Change ${id}`, author: "Sam Reed",
    branch: "main", commit: `${id}00000000`, createdAt: daysAgo(days), liveAt: daysAgo(days), seconds: 48,
    steps: [], log: "", failure: null, canRollBack: false, ...more,
  }
}

export const failed = (id: string, days: number, more: Partial<Deployment> = {}) =>
  ready(id, days, {
    status: "error", liveAt: null, failure: { title: "The build stopped.", advice: "Try again." }, ...more,
  })
