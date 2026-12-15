import { Card } from "@/components/project/card"
import type { StorageCard as Storage } from "@/contract/projects"

import type { ProjectScreenProps } from "../registry"

export async function StorageCard({ project }: ProjectScreenProps) {
  return (
    <Card<Storage> title="File storage" project={project} segment="storage">
      {({ files }) => (
        <p className="text-muted-foreground">{files === 0 ? "No files yet" : files === 1 ? "1 file" : `${files} files`}</p>
      )}
    </Card>
  )
}
