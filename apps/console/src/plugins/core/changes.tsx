import type { Activity, Team } from "@/contract/team"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { ActivityList } from "./activity-list"

/** What people changed, in the whole team or in one project. */
export async function Changes({ project }: { project?: string }) {
  const [activity, team, capabilities] = await Promise.all([
    api<Activity>(`/console/activity${project ? `?${new URLSearchParams({ project })}` : ""}`),
    api<Team>("/team"),
    getCapabilities(),
  ])
  const names = Object.fromEntries(team.members.map((m) => [m.email, m.full_name || m.email]))
  return <ActivityList first={activity} names={names} teamSlug={capabilities.team.slug} project={project} />
}
