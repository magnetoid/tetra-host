import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import type { UptimeCard as Uptime } from "@/contract/projects"
import { formatDay } from "@/lib/format"

import type { ProjectScreenProps } from "../registry"

export async function UptimeCard({ project }: ProjectScreenProps) {
  return (
    <Card<Uptime> title="Uptime" project={project} segment="uptime">
      {({ checks, outages, since }) => {
        if (checks.length === 0) return <p className="text-muted-foreground">No checks yet. Add one in the project's settings.</p>
        const down = checks.filter((c) => c.status === "down")
        const counted = since ? `${outages === 0 ? "No outages" : outages === 1 ? "1 outage" : `${outages} outages`} in the last 30 days, counting since ${formatDay(since)}` : "Not checked yet"
        return (
          <>
            <p>
              <StatusDot tone={down.length ? "error" : "ok"} className="mr-2" />
              {down.length === 0
                ? checks.length === 1 ? "Up" : `All ${checks.length} up`
                : `Down: ${down.map((c) => c.name).join(", ")}`}
            </p>
            <p className="text-[13px] text-muted-foreground">{counted}</p>
          </>
        )
      }}
    </Card>
  )
}
