import { MoveToProject } from "@/components/settings/move-to-project"
import type { ProjectSummary, TeamBucket } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

/** Team Settings: the buckets made before buckets belonged to projects. */
export async function TeamBuckets() {
  const [buckets, projects, { person }] = await Promise.all([
    api<TeamBucket[]>("/storage/buckets"),
    api<ProjectSummary[]>("/console/projects"),
    getCapabilities(),
  ])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Buckets in no project</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The team made these before buckets belonged to projects. Apps still reach them. Each project's own buckets are
        in its settings.
      </p>
      <MoveToProject
        label="Buckets in no project"
        items={buckets.filter((b) => !b.project).map((b) => ({ id: b.name, name: b.display_name || b.name, detail: b.name }))}
        projects={projects.map(({ slug, name }) => ({ slug, name }))}
        moveTo={(project, id) => `/console/projects/${encodeURIComponent(project)}/storage/${encodeURIComponent(id)}/move`}
        canMove={person.role !== "member"}
      />
    </section>
  )
}
