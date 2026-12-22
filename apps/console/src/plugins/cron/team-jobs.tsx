import { MoveToProject } from "@/components/settings/move-to-project"
import type { ProjectSummary, TeamJob } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { cronWords } from "@/lib/cron-words"

/** Team Settings: the cron jobs made before jobs belonged to projects. */
export async function TeamJobs() {
  const [jobs, projects] = await Promise.all([api<TeamJob[]>("/jobs"), api<ProjectSummary[]>("/console/projects")])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Cron jobs in no project</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The team made these before cron jobs belonged to projects. They still run. Each project's own jobs are in its
        settings.
      </p>
      <MoveToProject
        label="Cron jobs in no project"
        items={jobs.filter((j) => !j.project).map((j) => ({
          id: j.id, name: j.name, detail: `${cronWords(j.cron) ?? j.cron}, ${j.method} ${j.url}`,
        }))}
        projects={projects.map(({ slug, name }) => ({ slug, name }))}
        moveTo={(project, id) => `/console/projects/${encodeURIComponent(project)}/cron-jobs/${encodeURIComponent(id)}/move`}
      />
    </section>
  )
}
