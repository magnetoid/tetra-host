import { LinkMenu } from "@/components/ui/link-menu"
import type { ProjectAddresses } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { AppAddresses } from "./app-addresses"
import { RoutingNotice } from "./routing-notice"

export async function ProjectDomains({ project, app }: ProjectScreenProps) {
  const { slug, mainApp } = project
  const env = project.environment.slug
  const data = await api<ProjectAddresses>(
    `/console/projects/${encodeURIComponent(slug)}/domains?${new URLSearchParams({ env, ...(app && { app }) })}`,
  )
  const apps = project.services.filter((s) => s.kind === "app")
  return (
    <>
      <RoutingNotice />
      {apps.length > 1 && (
        <div className="mb-5 flex items-center gap-2.5">
          <span aria-hidden="true">App</span>
          <LinkMenu
            label="App"
            options={apps.map((a) => ({
              label: a.name, href: projectLink(slug, "domains", { env, app: a.name, mainApp }), current: a.name === app,
            }))}
          />
        </div>
      )}
      <AppAddresses key={`${env} ${app}`} project={slug} env={env} initial={data} />
    </>
  )
}
