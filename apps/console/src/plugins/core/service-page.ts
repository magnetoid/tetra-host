import { segmentOf, type Item } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { appLink, projectLink } from "@/lib/project-link"

/** A service whose kind has a page, from a plugin that is on, leads to it, and any other app to its own page. */
export function pageOf(project: ProjectDetail, service: Service, pages: Item[]): string | null {
  const page = pages.find((item) => item.kind === service.kind)
  const env = project.environment.slug
  if (page) return projectLink(project.slug, `${segmentOf(page)}/${encodeURIComponent(service.ref)}`, { env })
  return service.kind === "app" ? appLink(project.slug, service.name, "overview", { env }) : null
}
