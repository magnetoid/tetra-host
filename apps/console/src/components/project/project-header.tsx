import Link from "next/link"

import { Button } from "@/components/ui/button"
import { LinkMenu } from "@/components/ui/link-menu"
import { segmentOf, type Item } from "@/contract/plugins"
import type { Environment, ProjectDetail } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import { DeployButton } from "./deploy-button"

const KINDS: Environment["kind"][] = ["production", "staging", "preview"]

/** Name, environment, app and main actions, with the tabs below. The same on every tab. */
export function ProjectHeader({
  project,
  tabs,
  tab,
  path,
  app,
  picksApp,
}: {
  project: ProjectDetail
  tabs: Item[]
  tab: string
  /** Where the pickers lead: the open tab, with its section if it has one. */
  path: string
  app: string | null
  picksApp: boolean
}) {
  const { slug, name, environment, environments, mainApp, address } = project
  const env = environment.slug
  const apps = project.services.filter((s) => s.kind === "app")
  const deploys = apps.find((s) => s.name === (picksApp ? app : mainApp))
  return (
    <header className="border-b border-border px-4 pt-4 wide:px-8 wide:pt-5">
      <title>{`${name}, ${tabs.find((t) => segmentOf(t) === tab)?.label ?? "Not available"} | Tetra`}</title>
      <div className="mx-auto max-w-[1016px]">
        <div className="mb-3.5 flex flex-wrap items-center gap-3">
          <h1 className="max-w-full truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{name}</h1>
          <LinkMenu
            label="Environment"
            options={[...environments]
              .sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind))
              .map((e) => ({
                label: e.kind === "preview" ? `${e.name} (preview)` : e.name,
                href: projectLink(slug, path, { env: e.slug, app, mainApp }),
                current: e.slug === env,
              }))}
          />
          {picksApp && apps.length > 1 && (
            <LinkMenu
              label="App"
              options={apps.map((a) => ({
                label: a.name,
                href: projectLink(slug, path, { env, app: a.name, mainApp }),
                current: a.name === app,
              }))}
            />
          )}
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
                mainApp={mainApp}
                label={apps.length > 1 ? `Deploy ${deploys.name}` : "Deploy"}
              />
            )}
          </div>
        </div>
        <nav aria-label="Project" className="flex gap-[22px] overflow-x-auto px-0.5 pt-0.5">
          {tabs.map((item) => (
            <Link
              key={item.id}
              href={projectLink(slug, segmentOf(item), { env, app, mainApp })}
              aria-current={segmentOf(item) === tab ? "page" : undefined}
              className="border-b-2 border-transparent pt-2 pb-2.5 whitespace-nowrap text-muted-foreground -outline-offset-2 hover:text-foreground aria-[current]:border-primary aria-[current]:font-medium aria-[current]:text-foreground"
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  )
}
