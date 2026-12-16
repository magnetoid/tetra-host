import { redirect } from "next/navigation"

import { SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"

export default async function DomainHome({ params }: { params: Promise<{ name: string }> }) {
  const [{ name }, { items, person }] = await Promise.all([params, getCapabilities()])
  const first = items.domain_tabs[0]
  if (first) redirect(`/domains/${name}/${segmentOf(first)}`)
  return <Page><SwitchedOff role={person.role} /></Page>
}
