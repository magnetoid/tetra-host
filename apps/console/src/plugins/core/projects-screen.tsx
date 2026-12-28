import type { ImportSummary } from "@/contract/imports"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { ApiError, UnreachableError } from "@/lib/errors"
import { requestTime } from "@/lib/request-time"

import { ProjectList } from "./project-list"

export async function ProjectsScreen() {
  const [projects, capabilities, imports] = await Promise.all([
    api<ProjectSummary[]>("/console/projects"),
    getCapabilities(),
    api<ImportSummary[]>("/console/imports").catch((error: unknown) => {
      if (error instanceof ApiError || error instanceof UnreachableError) return null
      throw error
    }),
  ])
  return <ProjectList projects={projects} imports={Array.isArray(imports) ? imports : []} importsUnavailable={!Array.isArray(imports)} newItems={capabilities.items.new_items} now={requestTime().toISOString()} />
}
