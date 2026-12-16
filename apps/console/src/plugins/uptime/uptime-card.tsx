import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import type { UptimeCard as Uptime } from "@/contract/projects"
import { formatDay } from "@/lib/format"

import type { ProjectScreenProps } from "../registry"

export async function UptimeCard({ project }: ProjectScreenProps) {
  return (
    <Card<Uptime> title="Uptime" project={project} segment="uptime">
      {({ up, outages, since }) => (
        <p>
          <StatusDot tone={up ? "ok" : "error"} className="mr-2" />
          {`${up ? "Up" : "Down"}, ${outages === 0 ? "no outages" : outages === 1 ? "1 outage" : `${outages} outages`} since counting began on ${formatDay(since)}`}
        </p>
      )}
    </Card>
  )
}
