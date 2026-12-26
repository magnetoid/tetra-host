import { AdminPage } from "@/components/settings/admin-page"

export default async function AdminSectionPage({ params }: { params: Promise<{ section: string }> }) {
  return AdminPage({ section: (await params).section })
}
