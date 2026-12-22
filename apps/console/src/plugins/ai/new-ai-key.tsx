import type { AiAccess, ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { NewItemProps } from "../registry"
import { NewAiKeyForm } from "./new-ai-key-form"

export async function NewAiKey({ project }: NewItemProps) {
  const projects = (await api<ProjectSummary[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug ?? projects[0]?.slug
  if (!into) {
    return <p className="max-w-[560px] text-muted-foreground">Make a project first. A key belongs to one.</p>
  }
  // Whether keys can be made is the platform's, the same for every project.
  const { configured } = await api<AiAccess>(`/console/projects/${encodeURIComponent(into)}/ai-access`)
  if (!configured) {
    return (
      <section className="max-w-[560px]">
        <h2 className="text-base font-semibold">AI model access</h2>
        <p className="mt-1.5 text-muted-foreground">AI access isn't set up on this platform yet.</p>
      </section>
    )
  }
  return <NewAiKeyForm projects={projects} project={into} />
}
