import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"
import { DeleteProject } from "./delete-project"

export async function GeneralSection({ project }: ProjectScreenProps) {
  const apps = project.services.filter((s) => s.kind === "app").map((s) => s.name)
  return (
    <SettingsSection
      title="General"
      project={project}
      section="general"
      fields={[
        { name: "name", label: "Project name" },
        ...(apps.length > 1
          ? [{ name: "mainApp", label: "Main app", help: "Overview, Visit site and Deploy are about this app.", options: apps }]
          : []),
      ]}
    >
      <DeleteProject slug={project.slug} name={project.name} services={project.services.filter((s) => s.everRan).map((s) => s.name)} />
    </SettingsSection>
  )
}
