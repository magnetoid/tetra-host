import { Suspense } from "react"

import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { ProjectScreenProps } from "@/plugins/registry"

import { ServiceGroupLoading } from "./service-group"

/** What a project has besides apps and databases, from the plugins that are on. */
export async function AllPluginServices(props: ProjectScreenProps) {
  const capabilities = await getCapabilities()
  return capabilities.items.overview_services.map((item) => (
    <Suspense key={item.id} fallback={<ServiceGroupLoading title={item.label} />}>
      {openScreen(capabilities, "overview_services", segmentOf(item), props)}
    </Suspense>
  ))
}
