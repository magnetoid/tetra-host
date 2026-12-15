import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"
import { DeleteProject } from "./delete-project"

export async function GeneralSection({ project }: ProjectScreenProps) {
  return (
    <SettingsSection title="General" project={project} section="general" fields={[{ name: "name", label: "Project name" }]}>
      <DeleteProject slug={project.slug} name={project.name} services={project.services.map((s) => s.name)} />
    </SettingsSection>
  )
}
