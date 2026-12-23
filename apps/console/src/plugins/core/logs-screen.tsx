import type { ProjectScreenProps } from "../registry"
import { LogsView } from "./logs-view"

export function LogsScreen({ project, app, searchParams }: ProjectScreenProps) {
  if (!app) return null
  const query = new URLSearchParams({ env: project.environment.slug, app })
  const path = `/console/projects/${encodeURIComponent(project.slug)}/logs?${query}`
  return <LogsView key={path} path={path} name={`${app}-logs`} level={searchParams.level === "error" ? "error" : "all"} />
}
