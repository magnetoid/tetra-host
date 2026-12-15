import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

export default async function NewPage({ params }: { params: Promise<{ item: string }> }) {
  const { item } = await params
  const capabilities = await getCapabilities()
  const screen = openScreen(capabilities, "new_items", item)
  return (
    <Page>
      {screen ? (
        <>
          <PageHeader title="New" />
          {screen}
        </>
      ) : (
        <SwitchedOff role={capabilities.person.role} />
      )}
    </Page>
  )
}
