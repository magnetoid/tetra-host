import { redirect } from "next/navigation"

import { SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"

/** Leads to the first section. */
export default async function AccountPage() {
  const { person, items } = await getCapabilities()
  const [first] = items.account_sections
  if (first) redirect(`/account/${segmentOf(first)}`)
  return <Page><SwitchedOff role={person.role} /></Page>
}
