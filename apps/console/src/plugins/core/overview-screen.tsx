import { AddApp } from "@/components/project/add-app"
import { ServiceGroup, ServiceRows, type ServiceRow } from "@/components/project/service-group"
import { ServiceMenu } from "@/components/project/service-menu"
import { isWell, stateOf } from "@/components/project/service-state"
import { KeepRefreshing } from "@/components/project/use-refresh-while"
import { Card } from "@/components/ui/card"
import { segmentOf, type Capabilities, type Item } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { canChangeServices, getCapabilities, newServices } from "@/lib/capabilities"
import { formatDay } from "@/lib/format"
import { appLink, projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { KeptDataGroup } from "./kept-data"

/** All the project's services and how each is doing, then what plugins say about the project. */
export async function OverviewScreen({ project, cards, pluginServices }: ProjectScreenProps) {
  const { slug, environment, services, mainApp, keptData } = project
  const capabilities = await getCapabilities()
  const production = environment.kind === "production"
  const rows = (kind: Service["kind"]) =>
    services.filter((s) => s.kind === kind).map((s) => ({ id: s.id, ...rowOf(project, s, capabilities) }))
  const [apps, databases] = [rows("app"), rows("database")]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      {services.some((s) => s.deploying) && <KeepRefreshing />}
      {!mainApp && <AddApp project={project} newItems={newServices(capabilities, project)} />}
      {(services.length > 0 || keptData.length > 0 || production) && (
        <Card aria-labelledby="services" role="region">
          <h2 id="services" className="mb-3.5 text-base font-semibold">Services</h2>
          <div className="-mb-2">
            {apps.length > 0 && <ServiceGroup title="Apps"><ServiceRows rows={apps} /></ServiceGroup>}
            {databases.length > 0 && <ServiceGroup title="Databases"><ServiceRows rows={databases} /></ServiceGroup>}
            {/* Mail, DNS and storage belong to the project, not to one of its environments. */}
            {production && pluginServices}
            {keptData.length > 0 && (
              <KeptDataGroup project={slug} kept={keptData} canDelete={capabilities.person.role !== "member"} />
            )}
          </div>
        </Card>
      )}
      {production && mainApp && cards}
    </div>
  )
}

function rowOf(project: ProjectDetail, service: Service, capabilities: Capabilities): ServiceRow {
  const { address, detail } = service
  return {
    name: service.name,
    href: pageOf(project, service, capabilities.items.service_pages),
    detail: address ? (
      <>
        {detail}
        {" · "}
        <a href={`https://${address}`} target="_blank" rel="noreferrer" className="text-link hover:underline">
          {address}
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
      </>
    ) : detail,
    state: { good: isWell(service), busy: service.deploying, label: labelOf(service) },
    // A database's actions are the Databases plugin's, so they go with it.
    menu: canChangeServices(capabilities, project) && (service.kind === "app" || capabilities.plugins.includes("databases"))
      ? <ServiceMenu project={project.slug} env={project.environment.slug} service={service} />
      : null,
  }
}

function labelOf(service: Service): string {
  if (service.deploying) return "Deploying now"
  // Only an app from Git gets new versions, so only there the day says something.
  if (isWell(service) && service.origin === "git" && service.liveSince) return `Live since ${formatDay(service.liveSince)}`
  return stateOf(service)
}

/** A service whose kind has a page, from a plugin that is on, leads to it, and any other app to its own page. */
function pageOf(project: ProjectDetail, service: Service, pages: Item[]): string | null {
  const page = pages.find((item) => item.kind === service.kind)
  const env = project.environment.slug
  if (page) return projectLink(project.slug, `${segmentOf(page)}/${encodeURIComponent(service.ref)}`, { env })
  return service.kind === "app" ? appLink(project.slug, service.name, "overview", { env }) : null
}
