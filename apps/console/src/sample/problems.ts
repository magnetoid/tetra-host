import type { Problem, ProjectProblem, Service } from "@/contract/projects"

import { liveVersions, viewDeployment } from "./deployments"
import type { StoredProject, StoredService } from "./store"

export const CRASHES = "Keeps crashing"
const FAILED = {
  code: "Couldn't get the code", build: "Build failed", health: "Didn't start", live: "Couldn't go live",
  prepare: "Couldn't be installed", download: "Couldn't be downloaded", start: "Couldn't be started", check: "Didn't keep running",
}

/** What is wrong with a service, as `state.py` in the backend says it. Nothing while something is on its way. */
export function problemsOf(project: StoredProject, service: StoredService, now: Date): Problem[] {
  const { env, name, kind, state, wrong, busy } = service
  if (busy) return []
  const found: Problem[] = wrong ? [{ what: wrong, at: null, deployment: "", still: null }] : []
  if (kind === "database") return found
  const all = project.deployments.filter((d) => d.env === env && d.app === name)
  const [newest] = [...all].sort((a, b) => b.startedAt.getTime() - a.startedAt.getTime())
    .map((d) => viewDeployment(d, all, now)).filter((d) => d.status !== "cancelled")
  if (newest?.status !== "error") return newest && newest.status !== "ready" ? [] : found
  const step = newest.steps.find((s) => s.state === "failed")
  const [live] = liveVersions(all, now)
  return [...found, {
    what: step ? FAILED[step.name] : "Deployment failed", at: newest.createdAt, deployment: newest.id,
    still: live && state === "running" ? live.startedAt.toISOString() : null,
  }]
}

/** Those of all services that are shown, the main app's first. */
export const allProblems = (services: Service[], mainApp: string | null): ProjectProblem[] =>
  services
    .flatMap(({ name, kind, ref, problems }) => {
      const main = kind === "app" && name === mainApp
      return problems.map((p) => ({ ...p, service: name, kind, ref, main }))
    })
    .sort((a, b) => Number(b.main) - Number(a.main))
