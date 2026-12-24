import type { ProjectScreenProps } from "../registry"
import { Changes } from "./changes"

/** What people changed in the project. What an app writes is on that app's page. */
export async function ProjectActivityScreen({ project }: ProjectScreenProps) {
  return <Changes project={project.slug} />
}
