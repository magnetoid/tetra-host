import { Later } from "@/components/shell/later"
import { NotAvailable } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { getCapabilities } from "@/lib/capabilities"

export default async function AdminPage() {
  const { person } = await getCapabilities()
  if (person.role !== "platform_admin") {
    return (
      <Page>
        <NotAvailable what="Only platform admins can open this page." back={{ href: "/projects", label: "Go to Projects" }} />
      </Page>
    )
  }
  return (
    <Page>
      <PageHeader title="Platform admin" />
      <Later title="The whole platform" text="Teams, plans, servers and which plugins exist. Only platform admins see this." />
    </Page>
  )
}
