import { lasting, pick } from "@/components/project/environment-options"
import { placesFor } from "@/components/project/places"

import type { NewItemProps } from "../registry"
import { NewProjectForm } from "./new-project-form"

export async function NewProjectScreen({ project, env }: NewItemProps) {
  const { projects, project: into, environments } = await placesFor(project)
  const environment = into ? pick(lasting(environments ?? []), env) : undefined
  return <NewProjectForm projects={projects} into={into} environment={environment} />
}
