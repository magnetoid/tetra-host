import { lasting, pick } from "@/components/project/environment-options"
import { placesFor } from "@/components/project/places"
import { getCapabilities } from "@/lib/capabilities"

import type { NewItemProps } from "../registry"
import { NewProjectForm } from "./new-project-form"

export async function NewProjectScreen({ project, env }: NewItemProps) {
  const { projects, project: into, environments } = await placesFor(project)
  const environment = into ? pick(lasting(environments ?? []), env) : undefined
  const { person } = await getCapabilities()
  return <NewProjectForm projects={projects} into={into} environment={environment} canChangeKeys={person.role !== "member"} />
}
