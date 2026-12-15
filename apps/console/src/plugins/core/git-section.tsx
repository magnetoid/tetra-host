import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

export async function GitSection({ project, app }: ProjectScreenProps) {
  return (
    <SettingsSection
      title="Git"
      project={project}
      section="git"
      app={app}
      fields={[
        { name: "repository", label: "Git repository" },
        {
          name: "branch",
          label: "Branch to deploy",
          help: "Each push to this branch is deployed. Other branches get a preview.",
        },
      ]}
    />
  )
}
