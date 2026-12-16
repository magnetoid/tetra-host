import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import type { ErrorsCard as Errors } from "@/contract/projects"

import type { ProjectScreenProps } from "../registry"

export async function ErrorsCard({ project }: ProjectScreenProps) {
  return (
    <Card<Errors> title="Errors" project={project} segment="errors">
      {({ count }) => (
        <p>
          <StatusDot tone={count ? "error" : "ok"} className="mr-2" />
          {count ? `${count} new since the last deployment` : "None since the last deployment"}
        </p>
      )}
    </Card>
  )
}
