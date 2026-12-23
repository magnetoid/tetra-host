import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { Sections } from "@/components/shell/side-nav"
import { segmentOf } from "@/contract/plugins"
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
  const sections = capabilities.items.account_sections
  // Alone, it needs no list beside it.
  if (sections.length === 1) {
    return (
      <Page>
        <PageHeader title={sections.find((s) => segmentOf(s) === section)?.label ?? "Your account"} />
        {screen}
      </Page>
    )
  }
  return (
    <Page>
      <PageHeader title="Your account" />
      <Sections
        label="Your account"
        items={sections}
        current={section}
        hrefFor={(segment) => `/account/${segment}`}
      >
        {screen}
      </Sections>
    </Page>
  )
}
