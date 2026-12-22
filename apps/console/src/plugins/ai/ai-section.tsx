import type { AiAccess } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import type { ProjectScreenProps } from "../registry"
import { AiKeys } from "./ai-keys"

export async function AiSection({ project }: ProjectScreenProps) {
  const [access, { person }] = await Promise.all([
    api<AiAccess>(`/console/projects/${encodeURIComponent(project.slug)}/ai-access`),
    getCapabilities(),
  ])
  return <AiKeys key={project.slug} project={project.slug} initial={access} canChange={person.role !== "member"} />
}
