import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { Sections } from "@/components/shell/side-nav"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

/** A part of Settings. `rest` is what follows it in the address, such as the plugin that was opened. */
export async function SettingsPage({ section, rest }: { section: string; rest?: string }) {
  const capabilities = await getCapabilities()
  const screen = openScreen(capabilities, "team_settings", section, { rest })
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
