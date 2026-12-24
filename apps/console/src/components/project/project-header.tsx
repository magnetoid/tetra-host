import { Tabs } from "@/components/shell/tabs"
import { Button } from "@/components/ui/button"
import { LinkMenu } from "@/components/ui/link-menu"
import { segmentOf, type Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import { DeployButton } from "./deploy-button"
import { environmentOptions } from "./environment-options"

/** Name, environment and main actions, with the tabs below. The same on every tab. */
export function ProjectHeader({
  project,
  tabs,
  tab,
  path,
}: {
  project: ProjectDetail
  tabs: Item[]
  tab: string
  /** Where the environments lead: the open tab, with its section if it has one. */
  path: string
}) {
  const { slug, name, environment, mainApp, address } = project
  const env = environment.slug
  const apps = project.services.filter((s) => s.kind === "app")
  const deploys = apps.find((s) => s.name === mainApp)
  return (
    <header className="border-b border-border px-4 pt-4 wide:px-8 wide:pt-2">
      <title>{`${name}, ${tabs.find((t) => segmentOf(t) === tab)?.label ?? "Not available"} | Tetra`}</title>
      <div className="mx-auto max-w-[1016px]">
        <div className="mb-3.5 flex flex-wrap items-center gap-3">
          <h1 className="max-w-full truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{name}</h1>
          <LinkMenu
            label="Environment"
            options={environmentOptions(project, (e) => projectLink(slug, path, { env: e }))}
          />
          <div className="flex max-w-full min-w-0 gap-3 wide:ml-auto">
            {address && mainApp && (
              <Button asChild>
                <a href={`https://${address}`} target="_blank" rel="noreferrer">
                  Visit site<span className="sr-only"> (opens in a new tab)</span>
                </a>
              </Button>
            )}
            {deploys?.origin === "git" && (
              <DeployButton
                key={`${env} ${deploys.name}`}
                project={slug}
                env={env}
                app={deploys.name}
                label={apps.length > 1 ? `Deploy ${deploys.name}` : "Deploy"}
              />
            )}
          </div>
        </div>
        <Tabs
          label="Project"
          tabs={tabs.map((item) => ({
            key: item.id, label: item.label, current: segmentOf(item) === tab,
            href: projectLink(slug, segmentOf(item), { env }),
          }))}
        />
      </div>
    </header>
  )
}
