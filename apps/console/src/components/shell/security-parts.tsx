import { Suspense } from "react"

import { CardLoading } from "@/components/project/card"
import { segmentOf, type Capabilities } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { SecurityCardProps, SecurityParts } from "@/plugins/registry"

/** What plugins say about security: of everything, or of one project. Each loads on its own. */
export async function SecurityCards(props: SecurityCardProps) {
  const capabilities = await getCapabilities()
  return capabilities.items.security_cards.map((item) => (
    <Suspense key={item.id} fallback={<CardLoading title={item.label} />}>
      {openScreen(capabilities, "security_cards", segmentOf(item), props)}
    </Suspense>
  ))
}

export function securityParts(capabilities: Capabilities, searchParams: Record<string, string | undefined>): SecurityParts {
  const { show } = searchParams
  return {
    tabs: capabilities.items.security_tabs.map((item) => ({ segment: segmentOf(item), label: item.label })),
    open: show ? openScreen(capabilities, "security_tabs", show, { searchParams }) : null,
    cards: <SecurityCards searchParams={searchParams} />,
  }
}
