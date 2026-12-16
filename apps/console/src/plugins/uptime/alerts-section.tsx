import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

export async function AlertsSection({ project }: ProjectScreenProps) {
  return (
    <SettingsSection
      classic="/monitors"
      title="Alerts"
      project={project}
      section="alerts"
      fields={[{ name: "email", label: "Email when the site is down", help: "Leave it empty to get no emails.", type: "email" }]}
    />
  )
}
