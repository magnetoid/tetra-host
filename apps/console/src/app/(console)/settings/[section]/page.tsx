import { SettingsPage } from "@/components/settings/settings-page"

export default async function Page({ params }: { params: Promise<{ section: string }> }) {
  return <SettingsPage section={(await params).section} />
}
