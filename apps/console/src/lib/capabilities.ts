import { cache } from "react"

import type { Rights } from "@/components/project/service-actions"
import { PLACES, segmentOf, type Capabilities, type Item, type Place } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"

import { api } from "./api-server"

/** What is on and what it adds, for the person asking. Read once per request. */
export const getCapabilities = cache(async (): Promise<Capabilities> => {
  // Loaded late: the screens in the registry use this file themselves.
  const [{ screenFor }, capabilities] = await Promise.all([
    import("@/plugins/registry"),
    api<Capabilities>("/meta/capabilities"),
  ])
  // The backend may be newer than this console, or for a moment older. A link must never lead nowhere.
  const items = Object.fromEntries(
    PLACES.map((place) => [place, (capabilities.items[place] ?? []).filter((item) => screenFor(place, item.id))]),
  ) as Capabilities["items"]
  return { ...capabilities, items }
})

/** Somebody who was given only some projects. Nothing that changes an app is for them. */
export const isLimited = ({ person }: Pick<Capabilities, "person">) => person.reach === "chosen"

/** With only the tabs and cards for what this person has of the project: a look at it, its mail, or both. */
export function inProject(capabilities: Capabilities, { access }: Pick<ProjectDetail, "access">): Capabilities {
  if (!isLimited(capabilities)) return capabilities
  const given = ["any", ...access.split("_and_")]
  const items = Object.fromEntries(
    PLACES.map((place) => [place, capabilities.items[place].filter((item) => given.includes(item.for_limited))]),
  ) as Capabilities["items"]
  return { ...capabilities, items }
}

export function findItem(capabilities: Capabilities, place: Place, segment: string): Item | undefined {
  return capabilities.items[place].find((item) => segmentOf(item) === segment)
}

/** Some screens only make sense for an app that is deployed from Git. */
export const fitsApp = (item: Item, app: Pick<Service, "origin">) => !item.for_git_apps || app.origin === "git"

/** Owners and admins add services. A preview follows its branch, so nobody does there. */
const canAddServices = ({ person }: Capabilities, { environment }: Pick<ProjectDetail, "environment">) =>
  person.role !== "member" && environment.kind !== "preview"

/** For `actionsFor`: what may be done with the services here. */
export const rightsIn = ({ person, plugins }: Capabilities, { environment }: Pick<ProjectDetail, "environment">): Rights => ({
  preview: environment.kind === "preview", mayChange: person.role !== "member", mayDeploy: person.reach !== "chosen",
  databases: plugins.includes("databases"),
})

/** What this person can add to the project here. */
export const newServices = (capabilities: Capabilities, project: Pick<ProjectDetail, "environment">): Item[] =>
  canAddServices(capabilities, project) ? capabilities.items.new_items : []
