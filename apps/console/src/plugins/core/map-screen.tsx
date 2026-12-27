import { unstable_rethrow } from "next/navigation"
import { Suspense } from "react"

import { isWell, labelOf } from "@/components/project/service-state"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import type { ProjectMapData } from "@/contract/map"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { canChangeServices, newServices } from "@/lib/capabilities"
import { opened, pageAddress, panelAddress } from "@/lib/panel-address"
import { appLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import type { MapCard } from "./map-card"
import { OverviewSwitch } from "./overview-switch"
import { ProjectMap } from "./project-map"
import { pageOf } from "./service-page"

type Read = Omit<ProjectMapData, "places"> & { places: ProjectMapData["places"] | null }

const NOTHING: Read = {
  problems: [], data: [], arrows: [], places: null, dataNote: "What failed and what uses what couldn't be read just now.",
}

/** The project's services as cards on a map, with what each uses. */
export async function MapScreen({ project, searchParams, pluginCards, panel, capabilities }: ProjectScreenProps & { capabilities: Capabilities }) {
  const { slug, environment, services } = project
  const env = environment.slug
  const read = await readMap(slug, env)
  const open = opened(searchParams.open)
  const card = services.find((s) => open && s.kind === open.kind && s.ref === open.ref)
  const shown = new URLSearchParams(Object.entries(searchParams).filter((entry): entry is [string, string] => entry[1] !== undefined))
  const page = pageAddress(shown, slug)
  // The list of deployments puts the id into the address by itself, and shows another one without loading anew.
  const loaded = new URLSearchParams(shown)
  if (shown.get("tab") === "deployments") loaded.delete("id")
  const key = (id: string) => `service:${id}`
  return (
    <ProjectMap
      // Another environment is another map.
      key={`${slug}/${env}`} project={slug} env={env}
      cards={services.map((s) => cardOf(project, s, read, capabilities))}
      pluginCards={pluginCards?.() ?? []}
      arrows={read.arrows.map((a) => ({ ...a, source: key(a.source), target: key(a.target) }))}
      places={read.places}
      open={card ? key(card.id) : null}
      canArrange={capabilities.person.role !== "member"}
      canChange={canChangeServices(capabilities, project)}
      newItems={newServices(capabilities, project)}
      note={read.dataNote}
      head={<OverviewSwitch project={slug} env={env} current="map" />}
      team={capabilities.team.slug}
      panel={open && page ? { title: card?.name ?? (open.kind === "app" ? open.ref : "Database"), page, address: shown.toString() } : null}
    >
      {/* Each page of a service loads on its own. Reading the same one again keeps what was typed into it. */}
      <Suspense key={loaded.toString()} fallback={<Loading><Skeleton className="w-2/5" /><Skeleton className="w-3/5" /></Loading>}>
        {panel}
      </Suspense>
    </ProjectMap>
  )
}

/** The cards are worth showing also without the rest. */
async function readMap(slug: string, env: string): Promise<Read> {
  try {
    return await api<ProjectMapData>(`/console/projects/${encodeURIComponent(slug)}/map?${new URLSearchParams({ env })}`)
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return NOTHING
  }
}

function cardOf(project: ProjectDetail, service: Service, read: Read, capabilities: Capabilities): MapCard {
  const { slug, environment: { slug: env } } = project
  const beside = (page: string) => panelAddress(page, slug) ?? page
  const page = pageOf(project, service, capabilities.items.service_pages)
  const failed = read.problems.find((p) => p.service === service.id)
  const logs = appLink(slug, service.name, "logs", { env })
  return {
    id: `service:${service.id}`, name: service.name, what: service.kind, detail: service.detail, service,
    href: page && beside(page),
    state: { good: isWell(service), busy: service.deploying, label: labelOf(service) },
    problem: failed ? { what: failed.what, href: beside(appLink(slug, service.name, "deployments", { env, id: failed.deployment })) }
      : service.crashing && service.kind === "app" ? { what: "Keeps crashing", href: beside(logs) } : undefined,
    data: read.data.find((d) => d.service === service.id)?.names ?? [],
    logs: service.kind === "app" && service.everRan ? beside(logs) : undefined,
  }
}
