import { ProjectsNotBuilt } from "@/components/project/projects-not-built"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { NotBuiltError } from "@/lib/errors"
import { requestTime } from "@/lib/request-time"

import { ProjectList } from "./project-list"

export async function ProjectsScreen() {
  let projects: ProjectSummary[]
  let capabilities: Capabilities
  try {
    ;[projects, capabilities] = await Promise.all([api<ProjectSummary[]>("/console/projects"), getCapabilities()])
  } catch (error) {
    if (error instanceof NotBuiltError) return <ProjectsNotBuilt />
    throw error
  }
  return <ProjectList projects={projects} newItems={capabilities.items.new_items} now={requestTime().toISOString()} />
}
