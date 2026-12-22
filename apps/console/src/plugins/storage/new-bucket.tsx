import type { ProjectSummary, Storage } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { NewItemProps } from "../registry"
import { NewBucketForm } from "./new-bucket-form"

export async function NewBucket({ project }: NewItemProps) {
  const projects = (await api<ProjectSummary[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug ?? projects[0]?.slug
  if (!into) {
    return <p className="max-w-[560px] text-muted-foreground">Make a project first. A bucket belongs to one.</p>
  }
  // Whether buckets can be made is the platform's, the same for every project.
  const { configured } = await api<Storage>(`/console/projects/${encodeURIComponent(into)}/storage`)
  if (!configured) {
    return (
      <section className="max-w-[560px]">
        <h2 className="text-base font-semibold">File storage</h2>
        <p className="mt-1.5 text-muted-foreground">File storage isn't set up on this platform yet.</p>
      </section>
    )
  }
  return <NewBucketForm projects={projects} project={into} />
}
