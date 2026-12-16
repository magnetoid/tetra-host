import type { Deployment, Step, StepName } from "@/contract/projects"

import type { StoredDeployment } from "./store"

/** How many different versions keep their image, as `registry_keep_images` in the backend. */
const KEPT_VERSIONS = 5

const total = (d: StoredDeployment) =>
  d.kind === "rollback" ? d.timing.health : d.timing.code + d.timing.build + d.timing.health

const secondsSince = (d: StoredDeployment, now: Date) => (now.getTime() - d.startedAt.getTime()) / 1000

const FAILURES = {
  build_error: {
    step: "build" as StepName,
    title: "The build stopped: a module is missing.",
    advice: "Add csv-parse to package.json, then push again.",
  },
  health_error: {
    step: "health" as StepName,
    title: "The new version didn't answer its health check.",
    advice: "Check that the app starts and that its health check page answers.",
  },
}

function statusOf(d: StoredDeployment, now: Date): Deployment["status"] {
  if (d.cancelledAt) return "cancelled"
  if (d.outcome === "imported") return "ready"
  const elapsed = secondsSince(d, now)
  if (d.outcome === "build_error") return elapsed >= d.timing.code + d.timing.build ? "error" : "building"
  if (elapsed < total(d)) return "building"
  return d.outcome === "health_error" ? "error" : "ready"
}

export const isRunning = (d: StoredDeployment, now: Date) => statusOf(d, now) === "building"

/** Cancelling stops being possible once the new version is starting. */
export const canCancel = (d: StoredDeployment, now: Date) =>
  isRunning(d, now) && d.kind !== "rollback" && secondsSince(d, now) < d.timing.code + d.timing.build

const liveAt = (d: StoredDeployment, now: Date): Date | null =>
  statusOf(d, now) !== "ready"
    ? null
    : d.outcome === "imported" ? d.startedAt : new Date(d.startedAt.getTime() + total(d) * 1000)

/** Newest first. `all` holds the deployments of one app in one environment. */
export function liveVersions(all: StoredDeployment[], now: Date): StoredDeployment[] {
  return all
    .filter((d) => liveAt(d, now))
    .sort((a, b) => liveAt(b, now)!.getTime() - liveAt(a, now)!.getTime())
}

export function canRollBackTo(d: StoredDeployment, all: StoredDeployment[], now: Date): boolean {
  const versions = liveVersions(all, now)
  if (d.outcome !== "ready" || !versions.includes(d) || versions[0].commit === d.commit) return false
  const kept = [...new Set(versions.map((v) => v.commit))].slice(0, KEPT_VERSIONS)
  return kept.includes(d.commit)
}

function stepsOf(d: StoredDeployment, now: Date): Step[] {
  if (d.outcome === "imported") return []
  const plan: [StepName, number][] = [["code", d.timing.code], ["build", d.timing.build], ["health", d.timing.health], ["live", 0]]
  const steps = d.kind === "rollback" ? plan.slice(2) : plan
  const failing = d.outcome === "ready" ? null : FAILURES[d.outcome].step
  const elapsed = secondsSince(d, d.cancelledAt ?? now)
  let begins = 0
  let stopped = false
  return steps.map(([name, seconds]) => {
    const ends = begins + seconds
    const started = elapsed >= begins
    begins = ends
    if (stopped || !started) return { name, state: "waiting", seconds: null }
    if (elapsed >= ends) {
      if (name !== failing) return { name, state: "done", seconds }
      stopped = true
      return { name, state: "failed", seconds }
    }
    stopped = true
    return { name, state: d.cancelledAt ? "failed" : "running", seconds: null }
  })
}

function logOf(d: StoredDeployment, steps: Step[]): string {
  if (d.outcome === "imported") return "Imported from another server."
  const lines = steps.flatMap(({ name, state }) => {
    if (state === "waiting") return []
    const failed = state === "failed"
    switch (name) {
      case "code":
        return [`Getting commit ${d.commit} from ${d.branch}`, ...(state === "done" ? ["Got 412 files"] : [])]
      case "build":
        if (failed && !d.cancelledAt)
          return ["Installing packages", "Building the app", "Error: Cannot find module 'csv-parse'", "The build stopped"]
        return ["Installing packages", "842 packages installed", "Building the app", ...(state === "done" ? ["Image saved"] : [])]
      case "health":
        return [
          "Starting the new version beside the old one",
          ...(state === "done" ? ["The health check page answered 200"] : []),
          ...(failed ? ["No answer from the health check page", "Stopped the new version. The old one is still live."] : []),
        ]
      case "live":
        return ["Sending visitors to the new version", "Live"]
    }
  })
  return [...lines, ...(d.cancelledAt ? ["Cancelled. The old version is still live."] : [])].join("\n")
}

export function viewDeployment(d: StoredDeployment, all: StoredDeployment[], now: Date): Deployment {
  const status = statusOf(d, now)
  const steps = stepsOf(d, now)
  const finished = status === "ready" || status === "error"
  const failure = status === "error" && d.outcome in FAILURES ? FAILURES[d.outcome as keyof typeof FAILURES] : null
  return {
    id: d.id,
    app: d.app,
    kind: d.kind,
    status,
    message: d.message,
    author: d.author,
    branch: d.branch,
    commit: d.commit,
    createdAt: d.startedAt.toISOString(),
    liveAt: liveAt(d, now)?.toISOString() ?? null,
    seconds: finished && d.outcome !== "imported" ? steps.reduce((sum, s) => sum + (s.seconds ?? 0), 0) : null,
    steps,
    log: logOf(d, steps),
    failure: failure && { title: failure.title, advice: failure.advice },
    canRollBack: canRollBackTo(d, all, now),
  }
}
