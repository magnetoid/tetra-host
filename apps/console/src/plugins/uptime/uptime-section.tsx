import { Later } from "@/components/shell/later"
import type { Uptime } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { NotBuiltError } from "@/lib/errors"

import type { ProjectScreenProps } from "../registry"
import { UptimeChecks } from "./uptime-checks"

export async function UptimeSection({ project }: ProjectScreenProps) {
  let uptime: Uptime
  try {
    uptime = await api<Uptime>(`/console/projects/${encodeURIComponent(project.slug)}/uptime`)
  } catch (error) {
    if (error instanceof NotBuiltError) {
      return <Later title="Uptime" text="Checks that your sites answer, and alerts when one doesn't." classic="/monitors" />
    }
    throw error
  }
  return <UptimeChecks key={project.slug} project={project.slug} initial={uptime} />
}
