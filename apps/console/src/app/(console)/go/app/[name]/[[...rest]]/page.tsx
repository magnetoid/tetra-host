import { redirect } from "next/navigation"

import type { TeamApp } from "@/contract/team-apps"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { projectLink } from "@/lib/project-link"

/** What the pages of an app were called, and the tab that has it now. The rest is on Overview. */
const TABS: Record<string, string> = { deployments: "deployments", env: "variables", metrics: "analytics" }

/** Where an old `/apps/{name}/{page}` address goes: the app's project, wherever it is now. */
export default async function GoToApp({ params }: { params: Promise<{ name: string; rest?: string[] }> }) {
  const [{ name: written, rest }, { team, items }] = await Promise.all([params, getCapabilities()])
  const name = decodeURIComponent(written)
  const services = await api<TeamApp[]>(`/teams/${encodeURIComponent(team.slug)}/apps`)
  const found = services.find((s) => s.kind === "app" && s.external_id === name)
  if (!found) redirect("/projects")
  const tab = TABS[rest?.[0] ?? ""] ?? "overview"
  // Analytics can be switched off.
  const there = items.project_tabs.some((item) => item.id.endsWith(`.${tab}`))
  redirect(projectLink(found.project.slug, there ? tab : "overview", { env: found.environment.slug, app: found.external_id }))
}
