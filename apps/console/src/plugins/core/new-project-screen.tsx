import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { NewItemProps } from "../registry"
import { NewProjectForm } from "./new-project-form"

export async function NewProjectScreen({ project, env }: NewItemProps) {
  const projects = (await api<ProjectSummary[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug
  return <NewProjectForm projects={projects} into={into} env={into && env} />
}
