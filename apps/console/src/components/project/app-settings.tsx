import { Sections } from "@/components/shell/side-nav"
import type { Capabilities, Item } from "@/contract/plugins"
import { segmentOf } from "@/contract/plugins"
import { fitsApp } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import { appLink } from "@/lib/project-link"
import type { AppScreenProps } from "@/plugins/registry"

import { OriginNote } from "./origin-note"

/** One section of an app's settings, beside the list of all that fit the app. */
export async function AppSettings({ item, capabilities, ...props }: AppScreenProps & { item: Item; capabilities: Capabilities }) {
  const { project, service } = props
  const section = segmentOf(item)
  return (
    <Sections
      label="App settings"
      items={capabilities.items.app_settings.filter((i) => fitsApp(i, service))}
      current={section}
      hrefFor={(segment) => appLink(project.slug, service.name, `settings/${segment}`, { env: project.environment.slug })}
    >
      {fitsApp(item, service) ? openScreen(capabilities, "app_settings", section, props) : <OriginNote origin={service.origin} />}
    </Sections>
  )
}
