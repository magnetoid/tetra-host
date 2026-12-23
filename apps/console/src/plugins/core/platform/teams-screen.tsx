import { Badge } from "@/components/ui/badge"
import type { PlatformTeam } from "@/contract/platform"
import { allPages } from "@/lib/all-pages"

import { TeamActions } from "./team-actions"
import { STATE, STATE_TONE } from "./words"

/** Every team on the platform. New ones wait here for a yes. */
export async function TeamsScreen() {
  const teams = await allPages<PlatformTeam>("/tenants")
  const waiting = teams.filter((t) => t.status === "pending")
  const others = teams.filter((t) => t.status !== "pending")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Teams</h2>
      <p className="mb-5 text-muted-foreground">Every team on this platform. New teams wait here until you approve them.</p>
      {teams.length === 0 ? (
        <p className="text-muted-foreground">No teams yet. A team appears here when somebody signs up.</p>
      ) : (
        <ul aria-label="Teams" className="max-w-[760px] divide-y divide-border border-y border-border">
          {[...waiting, ...others].map((team) => (
            <li key={team.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              <div className="min-w-0 flex-1 basis-[180px]">
                <p className="truncate font-medium">{team.name}</p>
                <p className="truncate text-[13px] text-muted-foreground">{team.slug}</p>
              </div>
              <span className="text-[13px] text-muted-foreground">{team.plan_key || "No plan"}</span>
              <Badge tone={STATE_TONE[team.status]}>{STATE[team.status]}</Badge>
              <TeamActions team={team} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
