import { SettingsSection } from "@/components/project/settings-section"
import { getCapabilities } from "@/lib/capabilities"

import type { AppScreenProps } from "../registry"
import { PushDeploys } from "./push-deploys"
import { RepositoryKeyPart } from "./repository-key"

export async function GitSection({ project, app }: AppScreenProps) {
  const { person } = await getCapabilities()
  const query = new URLSearchParams({ env: project.environment.slug, app })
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
      after={({ repository, branch, pushes, pushUrl }) => (
        <>
          <RepositoryKeyPart key={repository} repository={repository} canChange={person.role !== "member"} />
          <PushDeploys
            path={path}
            branch={branch}
            pushes={pushes ?? "no"}
            pushUrl={pushUrl ?? ""}
            canChange={person.role !== "member"}
          />
        </>
      )}
    />
  )
}
