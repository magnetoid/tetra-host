import { OriginNote } from "@/components/project/origin-note"
import type { Variables } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { ProjectScreenProps } from "../registry"
import { VariablesEditor } from "./variables-editor"

export async function VariablesScreen({ project, app }: ProjectScreenProps) {
  const service = project.services.find((s) => s.kind === "app" && s.name === app)
  if (!service) return null
  if (service.origin === "imported" || service.origin === "template") {
    return (
      <>
        <OriginNote origin={service.origin} />
        <p className="mt-2 text-muted-foreground">Its variables are part of how it was set up and can't be changed here yet.</p>
      </>
    )
  }
  const base = `/console/projects/${encodeURIComponent(project.slug)}/variables`
  const query = `?${new URLSearchParams({ env: project.environment.slug, app: service.name })}`
  const data = await api<Variables>(base + query)
  return <VariablesEditor key={base + query} base={base} query={query} initial={data} />
}
