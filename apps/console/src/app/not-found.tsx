import { Page } from "@/components/shell/page-header"
import { NotAvailable } from "@/components/shell/not-available"

export default function NotFound() {
  return (
    <main>
      <Page>
        <NotAvailable what="There is no page at this address." back={{ href: "/projects", label: "Go to Projects" }} />
      </Page>
    </main>
  )
}
