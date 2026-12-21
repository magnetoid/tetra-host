import { Later } from "@/components/shell/later"
import type { CronJobs as Jobs } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { NotBuiltError } from "@/lib/errors"

import type { ProjectScreenProps } from "../registry"
import { CronJobs } from "./cron-jobs"

export async function CronSection({ project }: ProjectScreenProps) {
  let jobs: Jobs
  try {
    jobs = await api<Jobs>(`/console/projects/${encodeURIComponent(project.slug)}/cron-jobs`)
  } catch (error) {
    if (error instanceof NotBuiltError) return <Later title="Cron jobs" text="Tasks that run on a schedule, such as every night." classic="/jobs" />
    throw error
  }
  return <CronJobs key={project.slug} project={project.slug} initial={jobs} />
}
