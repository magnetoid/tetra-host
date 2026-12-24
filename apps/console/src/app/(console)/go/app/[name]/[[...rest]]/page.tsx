import { redirect } from "next/navigation"

import { segmentOf } from "@/contract/plugins"
import type { TeamApp } from "@/contract/team-apps"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { appLink, projectLink } from "@/lib/project-link"

/** What the pages of an app were called, and the tab of its own page that has it now. */
const TABS = new Map([["deployments", "deployments"], ["env", "variables"]])

/** Where an old `/apps/{name}/{page}` address goes: the app's project, wherever it is now. */
export default async function GoToApp({ params }: { params: Promise<{ name: string; rest?: string[] }> }) {
  const [{ name: written, rest }, { team, items }] = await Promise.all([params, getCapabilities()])
  const name = decodeURIComponent(written)
  const services = await api<TeamApp[]>(`/teams/${encodeURIComponent(team.slug)}/apps`)
  const found = services.find((s) => s.kind === "app" && s.external_id === name)
  if (!found) redirect("/projects")
  const { project, environment: { slug: env }, external_id: app } = found
  const page = rest?.[0] ?? ""
  const tab = TABS.get(page)
  if (tab) redirect(appLink(project.slug, app, tab, { env }))
  // Analytics is the whole project's, and can be switched off.
  if (page === "metrics" && items.project_tabs.some((item) => segmentOf(item) === "analytics")) {
    redirect(projectLink(project.slug, "analytics", { env, app }))
  }
  redirect(appLink(project.slug, app, "overview", { env }))
}
