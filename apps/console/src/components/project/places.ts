import type { Environment, ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"

/** The projects to offer, and the environments of the one "+ New" was opened from. */
export async function placesFor(
  project?: string,
): Promise<{ projects: { slug: string; name: string }[]; project?: string; environments?: Environment[] }> {
  const projects = (await api<{ slug: string; name: string }[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug
  if (!into) return { projects }
  const detail = await api<ProjectDetail>(`/console/projects/${encodeURIComponent(into)}`)
  return { projects, project: into, environments: detail.environments }
}
