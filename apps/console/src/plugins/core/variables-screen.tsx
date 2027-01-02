import { OriginNote } from "@/components/project/origin-note"
import { StaysCurrent } from "@/components/project/use-refresh-while"
import type { Variables } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"

import type { AppScreenProps } from "../registry"
import { VariablesEditor } from "./variables-editor"

export async function VariablesScreen({ project, service }: AppScreenProps) {
  if (service.origin === "imported" || service.origin === "template") {
    return (
      <>
        <OriginNote origin={service.origin} />
        <p className="mt-2 text-muted-foreground">Its variables are part of how it was set up and can't be changed here yet.</p>
      </>
    )
  }
  const at = { project: project.slug, env: project.environment.slug, app: service.name }
  const base = `/console/projects/${encodeURIComponent(at.project)}/variables`
  const query = `?${new URLSearchParams({ env: at.env, app: at.app })}`
  const [data, capabilities] = await Promise.all([api<Variables>(base + query), getCapabilities()])
  return (
    <>
      <StaysCurrent busy={service.busy !== null} />
      <VariablesEditor key={base + query} {...at} base={base} query={query} initial={data} onlyNames={isLimited(capabilities)} />
    </>
  )
}
