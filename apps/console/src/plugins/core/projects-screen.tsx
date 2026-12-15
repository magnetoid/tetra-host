import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { requestTime } from "@/lib/request-time"

import { ProjectList } from "./project-list"

export async function ProjectsScreen() {
  const [projects, capabilities] = await Promise.all([api<ProjectSummary[]>("/console/projects"), getCapabilities()])
  return <ProjectList projects={projects} newItems={capabilities.items.new_items} now={requestTime().toISOString()} />
}
