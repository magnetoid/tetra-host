import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

export async function HealthCheckSection({ project, app }: ProjectScreenProps) {
  return (
    <SettingsSection
      title="Health check"
      project={project}
      section="health-check"
      app={app}
      fields={[
        { name: "path", label: "Page to check", help: "A new version goes live only after this page answers. Leave it empty to only check that the app accepts connections." },
        { name: "seconds", label: "Give up after", help: "In seconds.", type: "number" },
      ]}
    />
  )
}
