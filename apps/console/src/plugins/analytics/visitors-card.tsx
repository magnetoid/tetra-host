import { Card } from "@/components/project/card"
import type { VisitorsCard as Visitors } from "@/contract/projects"

import type { ProjectScreenProps } from "../registry"
import { Sparkline } from "@/components/ui/sparkline"
import { number } from "@/components/ui/totals"

export async function VisitorsCard({ project }: ProjectScreenProps) {
  return (
    <Card<Visitors> title="Visitors" project={project} segment="visitors">
      {({ total, days, note }) => {
        if (note) return <p className="text-muted-foreground">{note}</p>
        return (
          <>
            <div className="text-2xl font-semibold tracking-[-0.015em]">{number.format(total)}</div>
            <div className="text-[13px] text-muted-foreground">in the last 7 days</div>
            <Sparkline label="Visits per day" values={days} className="mt-2.5 h-[54px] w-full" />
          </>
        )
      }}
    </Card>
  )
}
