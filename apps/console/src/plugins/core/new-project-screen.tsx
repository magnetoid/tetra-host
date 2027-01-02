import { unstable_rethrow } from "next/navigation"

import { lasting, pick } from "@/components/project/environment-options"
import { placesFor } from "@/components/project/places"
import { TabLinks } from "@/components/ui/tab-links"
import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { gitSources } from "@/lib/open-screen"

import type { GitSource, NewItemProps } from "../registry"
import { NewProjectForm } from "./new-project-form"

const ADDRESS = "address"

/** A new app from Git: picked where a plugin offers that, or from the address of its repository. */
export async function NewProjectScreen({ project, env, searchParams = {} }: NewItemProps) {
  const [{ projects, project: into, environments }, capabilities] = await Promise.all([placesFor(project), getCapabilities()])
  const environment = into ? pick(lasting(environments ?? []), env) : undefined
  const { role } = capabilities.person
  const found = await Promise.all(gitSources(capabilities).map(async ({ item, source }) => ({
    name: item.label, from: segmentOf(item), Screen: source.Screen, ready: await isReady(source),
  })))
  // What isn't ready is only worth showing to who can make it so.
  const sources = found.filter(({ ready }) => ready || role === "platform_admin")
  const from = searchParams.from ?? sources.find(({ ready }) => ready)?.from ?? ADDRESS
  const chosen = sources.find((source) => source.from === from)
  const hrefOf = (to: string) => `/new/project?${new URLSearchParams({ ...(into && { project: into }), ...(env && { env }), from: to })}`
  return (
    <>
      {sources.length > 0 && (
        <div className="mb-6 flex">
          <TabLinks
            label="Where the code is"
            tabs={[...sources.map(({ name, from }) => ({ name, from })), { name: "From an address", from: ADDRESS }].map((tab) => ({
              name: tab.name, href: hrefOf(tab.from), current: tab.from === (chosen?.from ?? ADDRESS),
            }))}
          />
        </div>
      )}
      {chosen
        ? <chosen.Screen projects={projects} into={into} environment={environment} role={role} />
        : <NewProjectForm projects={projects} into={into} environment={environment} canChangeKeys={role !== "member"} />}
    </>
  )
}

/** An address can be typed whatever happens to the others. */
async function isReady(source: GitSource): Promise<boolean> {
  try {
    return await source.isReady()
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return false
  }
}
