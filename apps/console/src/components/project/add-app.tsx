import { Box } from "lucide-react"

import { NewMenu } from "@/components/shell/new-menu"
import { Empty } from "@/components/ui/empty"
import type { Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"

/** For a project, or an environment, that has no app yet. Without `newItems` for people who can't add one. */
export function AddApp({ project, newItems }: { project: ProjectDetail; newItems: Item[] }) {
  return (
    <Empty
      icon={Box} title="No app here yet"
      action={newItems.length > 0 && <NewMenu items={newItems} project={project.slug} env={project.environment.slug} />}
    >
      Add an app to put this project online.
    </Empty>
  )
}
