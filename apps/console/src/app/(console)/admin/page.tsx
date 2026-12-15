import { redirect } from "next/navigation"

import { PlatformAdminsOnly, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { segmentOf } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"

/** Leads to the first section. */
export default async function AdminPage() {
  const { person, items } = await getCapabilities()
  const [first] = items.admin_sections
  if (person.role === "platform_admin" && first) redirect(`/admin/${segmentOf(first)}`)
  return <Page>{person.role === "platform_admin" ? <SwitchedOff role={person.role} /> : <PlatformAdminsOnly />}</Page>
}
