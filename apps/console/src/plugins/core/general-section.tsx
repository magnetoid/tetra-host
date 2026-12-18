import { SettingsSection } from "@/components/project/settings-section"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { ProjectScreenProps } from "../registry"
import { DeleteProject } from "./delete-project"
import { MoveService } from "./move-service"

export async function GeneralSection({ project }: ProjectScreenProps) {
  const apps = project.services.filter((s) => s.kind === "app").map((s) => s.name)
  // A preview follows its branch: what is in it isn't moved by hand.
  const movable = project.environment.kind !== "preview" && project.services.length > 0
  const projects = movable ? (await api<ProjectSummary[]>("/console/projects")).map(({ slug, name }) => ({ slug, name })) : []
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
      {movable && <MoveService project={project} projects={projects} />}
      <DeleteProject slug={project.slug} name={project.name} services={project.services.filter((s) => s.everRan).map((s) => s.name)} />
    </SettingsSection>
  )
}
