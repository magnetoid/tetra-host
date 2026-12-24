import { SettingsPage } from "@/components/settings/settings-page"

export default async function Page({ params }: { params: Promise<{ plugin: string }> }) {
  return <SettingsPage section="plugins" rest={decodeURIComponent((await params).plugin)} />
}
