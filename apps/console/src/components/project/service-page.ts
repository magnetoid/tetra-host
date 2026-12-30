import { segmentOf, type Item } from "@/contract/plugins"
import type { Problem, ProjectDetail, Service } from "@/contract/projects"
import { appLink, projectLink } from "@/lib/project-link"

/** A service whose kind has a page, from a plugin that is on, leads to it, and any other app to its own page. */
export function pageOf(project: ProjectDetail, service: Service, pages: Item[]): string | null {
  const page = pages.find((item) => item.kind === service.kind)
  const env = project.environment.slug
  if (page) return projectLink(project.slug, `${segmentOf(page)}/${encodeURIComponent(service.ref)}`, { env })
  return service.kind === "app" ? appLink(project.slug, service.name, "overview", { env }) : null
}

/** Where more is told about a problem: the deployment that failed, the app's log, or the database's page. */
export function placeOf(project: ProjectDetail, service: Service, problem: Problem, pages: Item[]): string | null {
  if (service.kind !== "app") return pageOf(project, service, pages)
  const { slug, environment: { slug: env } } = project
  return problem.deployment
    ? appLink(slug, service.name, "deployments", { env, id: problem.deployment })
    : appLink(slug, service.name, "logs", { env })
}
