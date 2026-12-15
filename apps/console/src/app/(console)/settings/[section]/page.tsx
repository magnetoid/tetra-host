import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { Sections } from "@/components/shell/side-nav"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

export default async function SettingsPage({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params
  const capabilities = await getCapabilities()
  const screen = openScreen(capabilities, "team_settings", section)
  if (!screen) {
    return (
      <Page>
        <SwitchedOff role={capabilities.person.role} />
      </Page>
    )
  }
  return (
    <Page>
      <PageHeader title="Settings" />
      <Sections
        label="Settings"
        items={capabilities.items.team_settings}
        current={section}
        hrefFor={(segment) => `/settings/${segment}`}
      >
        {screen}
      </Sections>
    </Page>
  )
}
