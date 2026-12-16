import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

export async function BackupsSection({ project }: ProjectScreenProps) {
  return (
    <SettingsSection
      classic="/databases"
      title="Backups"
      project={project}
      section="backups"
      fields={[
        { name: "time", label: "Back up every day at", type: "time" },
        { name: "days", label: "Keep backups for", help: "In days.", type: "number" },
      ]}
    />
  )
}
