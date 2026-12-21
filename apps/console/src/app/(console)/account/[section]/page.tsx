import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { Sections } from "@/components/shell/side-nav"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

export default async function AccountSectionPage({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params
  const capabilities = await getCapabilities()
  const screen = openScreen(capabilities, "account_sections", section)
  if (!screen) {
    return (
      <Page>
        <SwitchedOff role={capabilities.person.role} />
      </Page>
    )
  }
  return (
    <Page>
      <PageHeader title="Your account" />
      <Sections
        label="Your account"
        items={capabilities.items.account_sections}
        current={section}
        hrefFor={(segment) => `/account/${segment}`}
      >
        {screen}
      </Sections>
    </Page>
  )
}
