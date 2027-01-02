import { SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { securityParts } from "@/components/shell/security-parts"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import { firstOfEach, type Search } from "@/lib/search"

export default async function MenuPage({ params, searchParams }: { params: Promise<{ menu: string }>; searchParams: Promise<Search> }) {
  const [{ menu }, search] = await Promise.all([params, searchParams])
  const capabilities = await getCapabilities()
  const searching = firstOfEach(search)
  const security = menu === "security" ? securityParts(capabilities, searching) : undefined
  return (
    <Page>{openScreen(capabilities, "menu", menu, { searchParams: searching, security }) ?? <SwitchedOff role={capabilities.person.role} />}</Page>
  )
}
