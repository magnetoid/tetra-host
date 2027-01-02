import { Suspense } from "react"

import { segmentOf } from "@/contract/plugins"
import { getCapabilities, inProject } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { ProjectScreenProps } from "@/plugins/registry"

import { CardLoading } from "./card"

/** What the plugins that are on add to Overview. Each card loads on its own. */
export async function OverviewCards(props: ProjectScreenProps) {
  const capabilities = inProject(await getCapabilities(), props.project)
  const items = capabilities.items.overview_cards
  if (items.length === 0) return null
  return (
    <section aria-label="From plugins" className="grid min-w-0 items-start gap-5 wide:grid-cols-2 [&>*]:min-w-0">
      {items.map((item) => (
        <Suspense key={item.id} fallback={<CardLoading title={item.label} />}>
          {openScreen(capabilities, "overview_cards", segmentOf(item), props)}
        </Suspense>
      ))}
    </section>
  )
}
