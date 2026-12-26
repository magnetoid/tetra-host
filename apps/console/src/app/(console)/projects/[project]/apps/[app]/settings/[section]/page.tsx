import { AppFrame } from "@/components/project/app-frame"
import { AppSettings } from "@/components/project/app-settings"
import { SwitchedOff } from "@/components/shell/not-available"
import { findItem } from "@/lib/capabilities"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; app: string; section: string }>; searchParams: Promise<Search> }

export default async function AppSettingsPage({ params, searchParams }: Props) {
  const [{ project: slug, app: name, section }, search] = await Promise.all([params, searchParams])
  return (
    <AppFrame slug={decodeURIComponent(slug)} app={decodeURIComponent(name)} tab="settings" search={search}>
      {(props, capabilities) => {
        const item = findItem(capabilities, "app_settings", section)
        if (!item) return <SwitchedOff role={capabilities.person.role} />
        return <AppSettings {...props} item={item} capabilities={capabilities} />
      }}
    </AppFrame>
  )
}
