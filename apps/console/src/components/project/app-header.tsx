import Link from "next/link"

import { Tabs } from "@/components/shell/tabs"
import { Button } from "@/components/ui/button"
import { JumpMenu } from "@/components/ui/jump-menu"
import { LinkMenu } from "@/components/ui/link-menu"
import { segmentOf, type Item } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { appLink, projectLink } from "@/lib/project-link"

import { environmentOptions } from "./environment-options"
import { StateLine } from "./service-group"
import type { Rights } from "./service-actions"
import { ServiceActions } from "./service-menu"
import { pageOf } from "./service-page"
import { stateOf } from "./service-state"

/** Whose app it is, how it is and what can be done with it, with its tabs below. The same on every tab. */
export function AppHeader({ project, service, tabs, tab, rights, pages }: {
  project: ProjectDetail
  service: Service
  tabs: Item[]
  tab: string
  rights: Rights
  /** The kinds of services that have a page of their own. */
  pages: Item[]
}) {
  const { slug, name, environment } = project
  const env = environment.slug
  const others = project.services.filter((s) => s.id !== service.id).flatMap((s) => {
    const href = pageOf(project, s, pages)
    return href ? [{ label: s.name, href }] : []
  })
  return (
    <header className="border-b border-border px-4 pt-4 wide:px-8 wide:pt-2">
      <title>{`${service.name}, ${tabs.find((t) => segmentOf(t) === tab)?.label ?? "Not available"} | ${name} | Tetra`}</title>
      <div>
        <Link href={projectLink(slug, "overview", { env })} className="block w-fit max-w-full truncate text-[13px] text-muted-foreground hover:text-foreground hover:underline">
          {name}
        </Link>
        <div className="mb-2 flex flex-wrap items-center gap-3">
          <div className="flex max-w-full min-w-0 items-center gap-1">
            <h1 className="truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{service.name}</h1>
            {others.length > 0 && <JumpMenu label="Other services" options={others} />}
          </div>
          {/* The app may have another name elsewhere, or not be there, so this leads to the project. */}
          <LinkMenu label="Environment" options={environmentOptions(project, (e) => projectLink(slug, "overview", { env: e }))} />
          <div className="flex max-w-full min-w-0 gap-3 wide:ml-auto">
            {service.address && (
              <Button asChild>
                <a href={`https://${service.address}`} target="_blank" rel="noreferrer">
                  Visit site<span className="sr-only"> (opens in a new tab)</span>
                </a>
              </Button>
            )}
            <ServiceActions key={`${env} ${service.name}`} project={slug} env={env} service={service} rights={rights} />
          </div>
        </div>
        <div className="mb-3 text-[13px] text-muted-foreground"><StateLine {...stateOf(project, service, [])} /></div>
        <Tabs
          label="App"
          tabs={tabs.map((item) => ({
            key: item.id, label: item.label, current: segmentOf(item) === tab,
            href: appLink(slug, service.name, segmentOf(item), { env }),
          }))}
        />
      </div>
    </header>
  )
}
