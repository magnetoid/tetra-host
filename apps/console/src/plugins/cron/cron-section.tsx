import { Later } from "@/components/shell/later"
import type { CronJob } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { NotBuiltError } from "@/lib/errors"
import { formatDay } from "@/lib/format"

import type { ProjectScreenProps } from "../registry"

export async function CronSection({ project }: ProjectScreenProps) {
  let jobs: CronJob[]
  try {
    jobs = await api<CronJob[]>(`/console/projects/${encodeURIComponent(project.slug)}/cron-jobs`)
  } catch (error) {
    if (error instanceof NotBuiltError) return <Later title="Cron jobs" text="Tasks that run on a schedule, such as every night."  classic="/jobs" />
    throw error
  }
  return (
    <section>
      <h2 id="cron-jobs" className="mb-[18px] text-base font-semibold">Cron jobs</h2>
      {jobs.length === 0 ? (
        <>
          <p className="font-medium">No cron jobs yet</p>
          <p className="mt-1 text-muted-foreground">A cron job runs a task on a schedule, such as every night. Adding one comes later.</p>
        </>
      ) : (
        <ul aria-labelledby="cron-jobs" className="border-t border-border">
          {jobs.map((job) => (
            <li key={job.name} className="border-b border-border py-3">
              <div className="font-medium">{job.name}</div>
              <div className="text-[13px] text-muted-foreground">{job.schedule}</div>
              <div className={`text-[13px] ${job.lastRun && !job.ok ? "text-status-err" : "text-muted-foreground"}`}>
                {job.lastRun ? `Last run ${job.ok ? "worked" : "failed"}, ${formatDay(job.lastRun)}` : "Hasn't run yet"}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
