import { PlatformAdminsOnly, SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { Sections } from "@/components/shell/side-nav"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

export default async function AdminSectionPage({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params
  const capabilities = await getCapabilities()
  const { role } = capabilities.person
  const screen = role === "platform_admin" ? openScreen(capabilities, "admin_sections", section) : null
  if (!screen) {
    return <Page>{role === "platform_admin" ? <SwitchedOff role={role} /> : <PlatformAdminsOnly />}</Page>
  }
  return (
    <Page>
      <PageHeader title="Platform admin" />
      <Sections
        label="Platform admin"
        items={capabilities.items.admin_sections}
        current={section}
        hrefFor={(segment) => `/admin/${segment}`}
      >
        {screen}
      </Sections>
    </Page>
  )
}
