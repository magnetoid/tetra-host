import Link from "next/link"

import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import type { UptimeCard as Uptime } from "@/contract/projects"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { formatDay } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

export async function UptimeCard({ project }: ProjectScreenProps) {
  const limited = isLimited(await getCapabilities())
  return (
    <Card<Uptime> title="Uptime" project={project} segment="uptime">
      {({ checks, outages, since }) => {
        if (checks.length === 0) return limited ? <p className="text-muted-foreground">No checks yet.</p> : (
          <p className="text-muted-foreground">
            No checks yet. Add one in the{" "}
            <Link href={projectLink(project.slug, "settings/alerts", { env: project.environment.slug })} className="text-link underline">project's settings</Link>.
          </p>
        )
        const [state, tone] = stateOf(checks)
        const counted = since
          ? `${outages === 0 ? "No outages" : outages === 1 ? "1 outage" : `${outages} outages`} in the last 30 days, counting since ${formatDay(since)}`
          : "Not checked yet"
        return (
          <>
            <p>
              <StatusDot tone={tone} className="mr-2" />
              {state}
            </p>
            <p className="text-[13px] text-muted-foreground">{counted}</p>
          </>
        )
      }}
    </Card>
  )
}

/** A check that hasn't run yet is neither up nor down. */
function stateOf(checks: Uptime["checks"]): [string, "ok" | "error" | "off"] {
  const names = (status: string) => checks.filter((c) => c.status === status).map((c) => c.name)
  const down = names("down")
  const waiting = names("unknown")
  const up = names("up")
  if (down.length) return [`Down: ${down.join(", ")}`, "error"]
  if (!waiting.length) return [up.length === 1 ? "Up" : `All ${up.length} up`, "ok"]
  const counted = up.length ? `${up.length} up. ` : ""
  return [`${counted}Not checked yet: ${waiting.join(", ")}`, "off"]
}
