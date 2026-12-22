import { MoveToProject } from "@/components/settings/move-to-project"
import type { ProjectSummary, TeamCheck } from "@/contract/projects"
import { api } from "@/lib/api-server"

/** Team Settings: the checks made before checks belonged to projects. */
export async function TeamChecks() {
  const [checks, projects] = await Promise.all([api<TeamCheck[]>("/account/monitors"), api<ProjectSummary[]>("/console/projects")])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Uptime checks in no project</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The team made these before checks belonged to projects. They are still checked. Each project's own checks are in
        its settings.
      </p>
      <MoveToProject
        label="Uptime checks in no project"
        items={checks.filter((c) => !c.project).map((c) => ({ id: c.id, name: c.name, detail: c.url }))}
        projects={projects.map(({ slug, name }) => ({ slug, name }))}
        moveTo={(project, id) => `/console/projects/${encodeURIComponent(project)}/uptime/${encodeURIComponent(id)}/move`}
      />
    </section>
  )
}
