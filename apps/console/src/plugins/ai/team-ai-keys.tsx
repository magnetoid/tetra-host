import { MoveToProject } from "@/components/settings/move-to-project"
import type { ProjectSummary, TeamAiKey } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { spendingOf } from "./words"

/** Team Settings: the AI keys made before keys belonged to projects. */
export async function TeamAiKeys() {
  const [keys, projects, { person }] = await Promise.all([
    api<TeamAiKey[]>("/ai/keys"),
    api<ProjectSummary[]>("/console/projects"),
    getCapabilities(),
  ])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">AI keys in no project</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The team made these before keys belonged to projects. They still work and cost money. Each project's own keys
        are in its settings.
      </p>
      <MoveToProject
        label="AI keys in no project"
        items={keys.filter((k) => !k.project).map((k) => ({
          id: k.hash, name: k.label || k.hash, detail: spendingOf({ used: k.usage_monthly ?? k.usage, limit: k.limit, known: !k.unknown }),
        }))}
        projects={projects.map(({ slug, name }) => ({ slug, name }))}
        moveTo={(project, id) => `/console/projects/${encodeURIComponent(project)}/ai-access/${encodeURIComponent(id)}/move`}
        canMove={person.role !== "member"}
      />
    </section>
  )
}
