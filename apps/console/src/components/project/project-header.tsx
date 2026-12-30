import { NewMenu } from "@/components/shell/new-menu"
import { Tabs } from "@/components/shell/tabs"
import { Button } from "@/components/ui/button"
import { LinkMenu } from "@/components/ui/link-menu"
import { segmentOf, type Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import { environmentOptions } from "./environment-options"
import { OtherProjects } from "./other-projects"
import { ProjectLine } from "./project-line"

/** Name, environment and main actions, with the tabs below. The same on every tab. */
export function ProjectHeader({
  project,
  tabs,
  tab,
  path,
  newItems,
  pages,
}: {
  project: ProjectDetail
  tabs: Item[]
  tab: string
  /** Where the environments lead: the open tab, with its section if it has one. */
  path: string
  newItems: Item[]
  /** The kinds of services that have a page of their own. */
  pages: Item[]
}) {
  const { slug, name, environment, mainApp, address } = project
  const env = environment.slug
  return (
    <header className="border-b border-border px-4 pt-4 wide:px-8 wide:pt-2">
      <title>{`${name}, ${tabs.find((t) => segmentOf(t) === tab)?.label ?? "Not available"} | Tetra`}</title>
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-3">
          <div className="flex max-w-full min-w-0 items-center gap-1">
            <h1 className="truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{name}</h1>
            <OtherProjects slug={slug} path={path} />
          </div>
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
            <NewMenu items={newItems} project={slug} env={env} />
          </div>
        </div>
        <ProjectLine project={project} pages={pages} />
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
