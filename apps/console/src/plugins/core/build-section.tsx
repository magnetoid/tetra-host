import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

export async function BuildSection({ project, app }: ProjectScreenProps) {
  return (
    <SettingsSection
      title="Build"
      project={project}
      section="build"
      app={app}
      fields={[
        { name: "folder", label: "Folder", help: "Change this if the app isn't at the top of the repository." },
        { name: "build", label: "Build command" },
        { name: "start", label: "Start command" },
      ]}
    />
  )
}
