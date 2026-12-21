import { PageHeader } from "@/components/shell/page-header"
import type { Activity, Team } from "@/contract/team"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { ActivityList } from "./activity-list"

export async function ActivityScreen() {
  const [activity, team, capabilities] = await Promise.all([
    api<Activity>("/console/activity"),
    api<Team>("/team"),
    getCapabilities(),
  ])
  const names = Object.fromEntries(team.members.map((m) => [m.email, m.full_name || m.email]))
  return (
    <>
      <PageHeader title="Activity" />
      <p className="mb-6 text-muted-foreground">What changed in your team, and who changed it.</p>
      <ActivityList first={activity} names={names} teamSlug={capabilities.team.slug} />
    </>
  )
}
