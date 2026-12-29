import type { Variables } from "@/contract/projects"

import { liveVersions } from "./deployments"
import { sameRepository } from "./repositories"
import type { StoredDeployment, StoredProject } from "./store"

const REFERENCE = /\$\{\{\s*([a-z][a-z0-9-]*)\.[a-z_]+\s*\}\}/g

/** What a deployment gives an app. The backend keeps only a hash of it. */
export const given = (project: StoredProject, app: string) =>
  JSON.stringify((project.variables[app] ?? []).map(({ key, value }) => [key, value]).sort())

/** Before the variables of an app change: those that are there at the start came with its first versions. */
export function rememberGiven(project: StoredProject, app: string): void {
  for (const d of project.deployments) if (d.app === app && d.got === undefined) d.got = given(project, app)
}

/** Before the repository of an app changes: its versions until now came from the old one. */
export function rememberRepository(project: StoredProject, app: string, repository: string): void {
  for (const d of project.deployments) if (d.app === app) d.repository ??= repository
}

/** Environments share an app's variables here, so a database in any of them will do. */
const namesNothing = (project: StoredProject, value: string) =>
  [...value.matchAll(REFERENCE)].some(([, name]) => !project.services.some((s) => s.kind === "database" && s.name === name))

const isFromElsewhere = (project: StoredProject, { app, repository }: StoredDeployment) =>
  repository !== undefined && !sameRepository(repository, project.settings[`git:${app}`]?.repository ?? "")

/** Whether an app runs with other variables than those that are saved, as `variables_seen.py` in the backend says it. */
export function waitingOf(project: StoredProject, env: string, app: string, now: Date): Pick<Variables, "waiting" | "applies" | "unreadable"> {
  const service = project.services.find((s) => s.kind === "app" && s.env === env && s.name === app)
  if (service?.origin !== "git") return { waiting: null, applies: "", unreadable: [] }
  const unreadable = (project.variables[app] ?? []).filter((v) => v.lost || namesNothing(project, v.value)).map((v) => v.key)
  const [live] = liveVersions(project.deployments.filter((d) => d.env === env && d.app === app), now)
  if (unreadable.length > 0 || !live) return { waiting: null, applies: "", unreadable }
  const waiting = live.got === null ? null : live.got !== undefined && live.got !== given(project, app)
  const preview = project.environments.find((e) => e.slug === env)?.kind === "preview"
  return { waiting, applies: preview || waiting === false || isFromElsewhere(project, live) ? "" : live.commit, unreadable }
}
