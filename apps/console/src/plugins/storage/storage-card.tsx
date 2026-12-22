import { Card } from "@/components/project/card"
import type { StorageCard as Storage } from "@/contract/projects"

import type { ProjectScreenProps } from "../registry"

export async function StorageCard({ project }: ProjectScreenProps) {
  return (
    <Card<Storage> title="File storage" project={project} segment="storage">
      {({ buckets }) =>
        buckets.length === 0 ? (
          <p className="text-muted-foreground">No buckets yet</p>
        ) : (
          <ul className="flex flex-wrap gap-x-4">
            {buckets.map((name) => <li key={name} className="min-w-0 wrap-anywhere">{name}</li>)}
          </ul>
        )
      }
    </Card>
  )
}
