import type { Variables } from "@/contract/projects"

import { liveVersions } from "./deployments"
import type { StoredProject } from "./store"

/** What a deployment gives an app. The backend keeps only a hash of it. */
export const given = (project: StoredProject, app: string) =>
  JSON.stringify((project.variables[app] ?? []).map(({ key, value }) => [key, value]).sort())

/** Before the variables of an app change: those that are there at the start came with its first versions. */
export function rememberGiven(project: StoredProject, app: string): void {
  for (const d of project.deployments) if (d.app === app && d.got === undefined) d.got = given(project, app)
}

/** Whether an app runs with other variables than those that are saved, as `variables_seen.py` in the backend says it. */
export function waitingOf(project: StoredProject, env: string, app: string, now: Date): Pick<Variables, "waiting" | "applies" | "unreadable"> {
  const service = project.services.find((s) => s.kind === "app" && s.env === env && s.name === app)
  if (service?.origin !== "git") return { waiting: null, applies: "", unreadable: [] }
  const unreadable = (project.variables[app] ?? []).filter((v) => v.lost).map((v) => v.key)
  const [live] = liveVersions(project.deployments.filter((d) => d.env === env && d.app === app), now)
  if (unreadable.length > 0 || !live) return { waiting: null, applies: "", unreadable }
  const waiting = live.got === null ? null : live.got !== undefined && live.got !== given(project, app)
  const preview = project.environments.find((e) => e.slug === env)?.kind === "preview"
  return { waiting, applies: preview || waiting === false ? "" : live.commit, unreadable }
}
