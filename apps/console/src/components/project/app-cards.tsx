import { Suspense } from "react"

import { segmentOf } from "@/contract/plugins"
import { fitsApp, getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { AppScreenProps } from "@/plugins/registry"

import { CardLoading } from "./card"

/** What the plugins that are on say about one app, on its Overview. Each card loads on its own. */
export async function AppCards(props: AppScreenProps) {
  const capabilities = await getCapabilities()
  return capabilities.items.app_cards.filter((item) => fitsApp(item, props.service)).map((item) => (
    <Suspense key={item.id} fallback={<CardLoading title={item.label} />}>
      {openScreen(capabilities, "app_cards", segmentOf(item), props)}
    </Suspense>
  ))
}
