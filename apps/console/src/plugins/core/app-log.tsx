import type { ProjectDetail } from "@/contract/projects"
import type { LevelFilter } from "@/lib/log-lines"

import { LogsView } from "./logs-view"

/** What one app writes. */
export function AppLog({ project, app, level }: { project: ProjectDetail; app: string; level?: LevelFilter }) {
  const query = new URLSearchParams({ env: project.environment.slug, app })
  const path = `/console/projects/${encodeURIComponent(project.slug)}/logs?${query}`
  return <LogsView key={path} path={path} name={`${app}-logs`} level={level} />
}
