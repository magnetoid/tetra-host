import { SettingsSection } from "@/components/project/settings-section"
import { getCapabilities } from "@/lib/capabilities"

import type { ProjectScreenProps } from "../registry"
import { PushDeploys } from "./push-deploys"

export async function GitSection({ project, app }: ProjectScreenProps) {
  const { person } = await getCapabilities()
  const query = new URLSearchParams({ env: project.environment.slug, ...(app && { app }) })
  const path = `/console/projects/${encodeURIComponent(project.slug)}/settings/git/pushes?${query}`
  return (
    <SettingsSection
      title="Git"
      project={project}
      section="git"
      app={app}
      fields={[
        { name: "repository", label: "Git repository" },
        { name: "branch", label: "Branch to deploy" },
      ]}
      after={({ branch, pushes, pushUrl }) => (
        <PushDeploys
          path={path}
          branch={branch}
          pushes={pushes ?? "no"}
          pushUrl={pushUrl ?? ""}
          canChange={person.role !== "member"}
        />
      )}
    />
  )
}
