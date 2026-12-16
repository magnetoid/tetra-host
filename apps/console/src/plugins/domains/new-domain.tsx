import type { ProjectDetail, ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { isNotFound } from "@/lib/errors"

import type { NewItemProps } from "../registry"
import { NewDomainForm } from "./new-domain-form"

export async function NewDomain({ project, env }: NewItemProps) {
  const projects = (await api<ProjectSummary[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug
  return <NewDomainForm projects={projects} start={into ? await read(into, env) : null} />
}

/** A preview can't have a domain, so started from there it goes to the project itself. */
async function read(slug: string, env?: string): Promise<ProjectDetail> {
  const path = `/console/projects/${encodeURIComponent(slug)}`
  if (env) {
    try {
      const found = await api<ProjectDetail>(`${path}?${new URLSearchParams({ env })}`)
      if (found.environment.kind !== "preview") return found
    } catch (error) {
      if (!isNotFound(error)) throw error
    }
  }
  return api<ProjectDetail>(path)
}
