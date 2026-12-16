import { SettingsSection } from "@/components/project/settings-section"

import type { ProjectScreenProps } from "../registry"

const PUSHES: Record<string, string> = {
  previews: "Each push to this branch is deployed. Other branches get a preview.",
  yes: "Each push to this branch is deployed.",
  no: "Pushes to this branch aren't deployed on their own yet. Use Deploy after a push.",
}

export async function GitSection({ project, app }: ProjectScreenProps) {
  return (
    <SettingsSection
      title="Git"
      project={project}
      section="git"
      app={app}
      fields={({ pushes }) => [
        { name: "repository", label: "Git repository" },
        { name: "branch", label: "Branch to deploy", help: PUSHES[pushes] ?? PUSHES.no },
      ]}
    />
  )
}
