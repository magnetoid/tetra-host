import { Suspense } from "react"

import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { UseCardProps } from "@/plugins/registry"

import { CardLoading } from "./card"

/** What a project's services use, or one app. Not in a preview, and there is nothing to say without services. */
export async function UseCards({ project, app }: UseCardProps) {
  if (project.environment.kind === "preview" || project.services.length === 0) return null
  const capabilities = await getCapabilities()
  return capabilities.items.use_cards.map((item) => (
    <Suspense key={item.id} fallback={<CardLoading title={item.label} />}>
      {openScreen(capabilities, "use_cards", segmentOf(item), { project, app })}
    </Suspense>
  ))
}
