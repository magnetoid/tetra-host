import { redirect } from "next/navigation"

import type { TeamApp } from "@/contract/team-apps"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { projectLink } from "@/lib/project-link"

/** Where an old `/databases/{id}` address goes: the database's page, wherever it is now. */
export default async function GoToDatabase({ params }: { params: Promise<{ id: string }> }) {
  const [{ id }, { team }] = await Promise.all([params, getCapabilities()])
  const services = await api<TeamApp[]>(`/teams/${encodeURIComponent(team.slug)}/apps`)
  const found = services.find((s) => s.kind === "database" && s.database_id === id)
  if (!found) redirect("/projects")
  redirect(projectLink(found.project.slug, `databases/${encodeURIComponent(id)}`, { env: found.environment.slug }))
}
