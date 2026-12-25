import { cookies, headers } from "next/headers"

import { AddApp } from "@/components/project/add-app"
import { ServiceGroup, ServiceRows, type ServiceRow } from "@/components/project/service-group"
import { ServiceMenu } from "@/components/project/service-menu"
import { isWell, labelOf } from "@/components/project/service-state"
import { KeepRefreshing } from "@/components/project/use-refresh-while"
import { Card } from "@/components/ui/card"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { canChangeServices, getCapabilities, newServices } from "@/lib/capabilities"
import { overviewView, VIEW_COOKIE } from "@/lib/overview-view"

import type { ProjectScreenProps } from "../registry"
import { KeptDataGroup } from "./kept-data"
import { MapScreen } from "./map-screen"
import { OverviewSwitch } from "./overview-switch"
import { pageOf } from "./service-page"

/** All the project's services and how each is doing, as a map or a list, then what plugins say about the project. */
export async function OverviewScreen(props: ProjectScreenProps) {
  const { project, searchParams, cards, pluginServices } = props
  const { slug, environment, services, mainApp, keptData } = project
  const [capabilities, remembered, browser] = await Promise.all([getCapabilities(), cookies(), headers()])
  const production = environment.kind === "production"
  const kept = keptData.length > 0 && (
    <KeptDataGroup project={slug} kept={keptData} canDelete={capabilities.person.role !== "member"} />
  )
  // There is nothing to see on a map without services. What `open` names is shown beside one.
  if (services.length > 0 && overviewView(searchParams.open ? "map" : searchParams.view, remembered.get(VIEW_COOKIE)?.value, browser.get("User-Agent")) === "map") {
    return (
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
        <MapScreen {...props} capabilities={capabilities} />
        <div className="mx-auto grid w-full max-w-[1016px] grid-cols-[minmax(0,1fr)] gap-5">
          {!mainApp && <AddApp project={project} newItems={newServices(capabilities, project)} />}
          {kept && <Card className="pt-2">{kept}</Card>}
          {production && mainApp && cards}
        </div>
      </div>
    )
  }
  const rows = (kind: Service["kind"]) =>
    services.filter((s) => s.kind === kind).map((s) => ({ id: s.id, ...rowOf(project, s, capabilities) }))
  const [apps, databases] = [rows("app"), rows("database")]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      {services.some((s) => s.deploying) && <KeepRefreshing />}
      {!mainApp && <AddApp project={project} newItems={newServices(capabilities, project)} />}
      {(services.length > 0 || keptData.length > 0 || production) && (
        <Card aria-labelledby="services" role="region">
          <div className="mb-3.5 flex items-center justify-between gap-3">
            <h2 id="services" className="text-base font-semibold">Services</h2>
            {services.length > 0 && <OverviewSwitch project={slug} env={environment.slug} current="list" />}
          </div>
          <div className="-mb-2">
            {apps.length > 0 && <ServiceGroup title="Apps"><ServiceRows rows={apps} /></ServiceGroup>}
            {databases.length > 0 && <ServiceGroup title="Databases"><ServiceRows rows={databases} /></ServiceGroup>}
            {/* Mail, DNS and storage belong to the project, not to one of its environments. */}
            {production && pluginServices}
            {kept}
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
