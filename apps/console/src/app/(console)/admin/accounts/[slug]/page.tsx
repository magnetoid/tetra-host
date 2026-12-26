import { AdminPage } from "@/components/settings/admin-page"

export default async function AdminAccountPage({ params }: { params: Promise<{ slug: string }> }) {
  return AdminPage({ section: "accounts", rest: decodeURIComponent((await params).slug) })
}
