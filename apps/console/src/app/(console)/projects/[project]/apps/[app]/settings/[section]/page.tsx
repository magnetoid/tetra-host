import { AppFrame } from "@/components/project/app-frame"
import { OriginNote } from "@/components/project/origin-note"
import { SwitchedOff } from "@/components/shell/not-available"
import { Sections } from "@/components/shell/side-nav"
import { fitsApp, findItem } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import { appLink } from "@/lib/project-link"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; app: string; section: string }>; searchParams: Promise<Search> }

export default async function AppSettingsPage({ params, searchParams }: Props) {
  const [{ project: slug, app: name, section }, search] = await Promise.all([params, searchParams])
  return (
    <AppFrame slug={decodeURIComponent(slug)} app={decodeURIComponent(name)} tab="settings" search={search}>
      {(props, capabilities) => {
        const { project, app, service } = props
        const item = findItem(capabilities, "app_settings", section)
        if (!item) return <SwitchedOff role={capabilities.person.role} />
        return (
          <Sections
            label="App settings"
            items={capabilities.items.app_settings.filter((i) => fitsApp(i, service))}
            current={section}
            hrefFor={(segment) => appLink(project.slug, app, `settings/${segment}`, { env: project.environment.slug })}
          >
            {fitsApp(item, service) ? openScreen(capabilities, "app_settings", section, props) : <OriginNote origin={service.origin} />}
          </Sections>
        )
      }}
    </AppFrame>
  )
}
