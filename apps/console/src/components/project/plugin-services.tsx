import { unstable_rethrow } from "next/navigation"
import { Suspense, createElement } from "react"

import type { Capabilities, Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities, inProject } from "@/lib/capabilities"
import { NotBuiltError } from "@/lib/errors"
import { serviceSources } from "@/lib/open-screen"
import type { ServiceSource } from "@/plugins/registry"

import { ServiceGroup, ServiceGroupLoading, ServiceRows, type PluginCards, type ServiceRow } from "./service-group"

/** What a project has besides apps and databases, from the plugins that are on. */
export async function AllPluginServices({ project }: { project: ProjectDetail }) {
  return serviceSources(inProject(await getCapabilities(), project)).map(({ item, source }) => (
    <Suspense key={item.id} fallback={<ServiceGroupLoading title={item.label} />}>
      <PluginServices item={item} source={source} project={project} />
    </Suspense>
  ))
}

/** A plugin's group. It is read on its own, and only it says so when that fails. */
async function PluginServices({ item: { label }, source, project }: {
  item: Item
  source: ServiceSource<unknown>
  project: ProjectDetail
}) {
  const found = await read(source, project)
  if (found === "not built") return null
  const note = found === null ? `${label} can't be read right now.` : found.length === 0 ? source.none(project) : null
  return (
    <ServiceGroup title={label}>
      {note ? <p className="py-2.5 text-muted-foreground">{note}</p>
        : found && <ServiceRows rows={found.map((row, n) => ({ ...row, id: `${n}` }))} />}
    </ServiceGroup>
  )
}

/** The same rows as cards for the map. Mail, storage and such belong to production. Null when they can't be read. */
export function pluginCards(capabilities: Capabilities, project: ProjectDetail): Promise<PluginCards | null>[] {
  if (project.environment.kind !== "production") return []
  return serviceSources(capabilities).filter(({ source }) => source.onMap).map(async ({ item, source }) => {
    const found = await read(source, project)
    if (found === "not built") return []
    return found && found.map(({ name, href, detail, state }) => ({
      id: `${item.id}:${name}`, title: item.label, icon: createElement(source.icon, { "aria-hidden": true }), name, href, detail, state,
    }))
  })
}

async function read(source: ServiceSource<unknown>, project: ProjectDetail): Promise<ServiceRow[] | null | "not built"> {
  try {
    return source.rows(await api(source.path(project)), project)
  } catch (error) {
    unstable_rethrow(error)
    if (error instanceof NotBuiltError) return "not built"
    console.error(error)
    return null
  }
}
