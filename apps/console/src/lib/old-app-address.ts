import type { ProjectDetail } from "@/contract/projects"

import { appLink, projectLink } from "./project-link"

/** Screens of apps that were tabs and settings of the project, and where the app's page has them. */
const MOVED = new Map([
  ["deployments", "deployments"],
  ["variables", "variables"],
  ["domains", "domains"],
  ["logs", "logs"],
  ["activity", "logs"],
  ...["git", "build", "health-check", "volumes"].map((s) => [`settings/${s}`, `settings/${s}`] as const),
])

/**
 * Where an address from before apps had their own page leads, or null when it is still the project's.
 * Bookmarks and mails hold such addresses. `path` is the tab, with its section if it has one.
 */
export function oldAppAddress(path: string, project: ProjectDetail, search: Record<string, string | undefined>): string | null {
  const tab = MOVED.get(path)
  // Activity had the log of an app beside the changes of the project, which are still there.
  const changes = path === "activity" && (search.view === "changes" || !(search.app || search.level))
  if (!tab || changes) return null
  const env = project.environment.slug
  const app = search.app || project.mainApp
  if (!app) return projectLink(project.slug, "overview", { env })
  return appLink(project.slug, app, tab, { env, id: search.id, level: search.level === "error" ? "error" : undefined })
}
