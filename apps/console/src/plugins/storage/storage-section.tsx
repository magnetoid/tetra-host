import type { Storage } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import type { ProjectScreenProps } from "../registry"
import { Buckets } from "./buckets"

export async function StorageSection({ project }: ProjectScreenProps) {
  const [storage, { person }] = await Promise.all([
    api<Storage>(`/console/projects/${encodeURIComponent(project.slug)}/storage`),
    getCapabilities(),
  ])
  return <Buckets key={project.slug} project={project.slug} initial={storage} canChange={person.role !== "member"} />
}
