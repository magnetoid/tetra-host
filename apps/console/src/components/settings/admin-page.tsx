import { Arrive } from "@/components/shell/arrive"
import { PlatformAdminsOnly, SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

/** A part of Platform admin, whose menu is the one on the left. `rest` is what follows it in the address, such as the account that was opened. */
export async function AdminPage({ section, rest }: { section: string; rest?: string }) {
  const capabilities = await getCapabilities()
  const { role } = capabilities.person
  const screen = role === "platform_admin" ? openScreen(capabilities, "admin_sections", section, { rest }) : null
  if (!screen) {
    return <Page>{role === "platform_admin" ? <SwitchedOff role={role} /> : <PlatformAdminsOnly />}</Page>
  }
  return (
    <Page>
      <PageHeader title="Platform admin" />
      <Arrive>{screen}</Arrive>
    </Page>
  )
}
