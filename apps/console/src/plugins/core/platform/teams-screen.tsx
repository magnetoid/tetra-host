import { Users } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Empty } from "@/components/ui/empty"
import { Cell, Row, Table } from "@/components/ui/table"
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
        <Empty icon={Users} title="No teams yet">A team appears here when somebody signs up.</Empty>
      ) : (
        <Table label="Teams" columns={["Team", "Plan", "State", "What you can do"]}>
          {[...waiting, ...others].map((team) => (
            <Row key={team.id}>
              <Cell className="basis-full">
                <p className="font-medium">{team.name}</p>
                <p className="text-[13px] text-muted-foreground">{team.slug}</p>
              </Cell>
              <Cell className="text-[13px] text-muted-foreground">{team.plan_key || "No plan"}</Cell>
              <Cell><Badge tone={STATE_TONE[team.status]}>{STATE[team.status]}</Badge></Cell>
              <Cell><TeamActions team={team} /></Cell>
            </Row>
          ))}
        </Table>
      )}
    </section>
  )
}
