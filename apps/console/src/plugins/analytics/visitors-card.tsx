import { Card } from "@/components/project/card"
import type { VisitorsCard as Visitors } from "@/contract/projects"

import type { ProjectScreenProps } from "../registry"

const number = new Intl.NumberFormat("en-GB")

export async function VisitorsCard({ project }: ProjectScreenProps) {
  return (
    <Card<Visitors> title="Visitors" project={project} segment="visitors">
      {({ total, days, note }) => {
        if (note) return <p className="text-muted-foreground">{note}</p>
        const highest = Math.max(1, ...days)
        const points = days.map((d, i) => `${(i / Math.max(1, days.length - 1)) * 300},${50 - (d / highest) * 46}`)
        return (
          <>
            <div className="text-2xl font-semibold tracking-[-0.015em]">{number.format(total)}</div>
            <div className="text-[13px] text-muted-foreground">in the last 7 days</div>
            <svg
              viewBox="0 0 300 54"
              preserveAspectRatio="none"
              role="img"
              aria-label={`Visits per day: ${days.map((d) => number.format(d)).join(", ")}`}
              className="mt-2.5 h-[54px] w-full text-primary"
            >
              <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </svg>
          </>
        )
      }}
    </Card>
  )
}
