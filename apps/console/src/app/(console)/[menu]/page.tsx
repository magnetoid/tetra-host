import { SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

export default async function MenuPage({ params }: { params: Promise<{ menu: string }> }) {
  const { menu } = await params
  const capabilities = await getCapabilities()
  return (
    <Page>{openScreen(capabilities, "menu", menu) ?? <SwitchedOff role={capabilities.person.role} />}</Page>
  )
}
