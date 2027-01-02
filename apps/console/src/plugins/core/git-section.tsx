import { SettingsSection } from "@/components/project/settings-section"
import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

import type { AppScreenProps } from "../registry"
import { PushDeploys } from "./push-deploys"
import { AppRepositoryKey } from "./repository-key"

/** A plugin reads the code and hears of pushes, so the app needs neither a key nor a webhook. */
const CONNECTED = "connected"

export async function GitSection(props: AppScreenProps) {
  const { project, app } = props
  const capabilities = await getCapabilities()
  const canChange = capabilities.person.role !== "member"
  const query = new URLSearchParams({ env: project.environment.slug, app })
  const path = `/console/projects/${encodeURIComponent(project.slug)}/settings/git/pushes?${query}`
  const plugins = capabilities.items.git_settings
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
          {plugins.map((item) => <div key={item.id}>{openScreen(capabilities, "git_settings", segmentOf(item), props)}</div>)}
          {pushes === CONNECTED ? plugins.length === 0 && (
            <p className="mt-8 border-t border-border pt-6 text-muted-foreground">
              This app is read through a plugin that is switched off. It goes on running, but it can't be deployed until a platform admin switches the plugin on.
            </p>
          ) : (
            <>
              <AppRepositoryKey repository={repository} canChange={canChange} />
              <PushDeploys path={path} branch={branch} pushes={pushes ?? "no"} pushUrl={pushUrl ?? ""} canChange={canChange} />
            </>
          )}
        </>
      )}
    />
  )
}
