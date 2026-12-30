import type { ReactNode } from "react"

import { Tabs } from "@/components/shell/tabs"
import { segmentOf, type Capabilities } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { findItem, fitsApp } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import { opened } from "@/lib/panel-address"
import { appLink } from "@/lib/project-link"

import { AppCards } from "./app-cards"
import { AppSettings } from "./app-settings"
import { OriginNote } from "./origin-note"
import { UseCards } from "./use-cards"

type PanelProps = {
  project: ProjectDetail
  searchParams: Record<string, string | undefined>
  capabilities: Capabilities
}

/** The pages of the service that `?open=` names, to show beside the map. Links in them lead to the real pages. */
export async function ServicePanel({ project, searchParams, capabilities }: PanelProps) {
  const open = opened(searchParams.open)
  const service = project.services.find((s) => s.kind === open?.kind && s.ref === open.ref)
  if (!service) return <Note>This service is no longer here.</Note>
  if (service.kind === "app") return <AppPanel project={project} searchParams={searchParams} capabilities={capabilities} service={service} />
  const page = capabilities.items.service_pages.find((item) => item.kind === service.kind)
  return (page && openScreen(capabilities, "service_pages", segmentOf(page), { project, app: project.mainApp, searchParams, id: service.ref })) ?? <SwitchedOff />
}

async function AppPanel({ project, searchParams, capabilities, service }: PanelProps & { service: Service }) {
  const { app_tabs: allTabs, app_settings: allSections } = capabilities.items
  const tabs = allTabs.filter((item) => fitsApp(item, service))
  const [tab, section] = (searchParams.tab ?? segmentOf(tabs[0])).split("/")
  const props = { project, app: service.name, service, searchParams }

  function screen() {
    const item = findItem(capabilities, "app_tabs", tab)
    if (!item) return <SwitchedOff />
    if (!fitsApp(item, service)) return <OriginNote origin={service.origin} />
    if (tab === "settings") {
      const chosen = section ? findItem(capabilities, "app_settings", section) : allSections.find((i) => fitsApp(i, service))
      return chosen ? <AppSettings {...props} item={chosen} capabilities={capabilities} /> : <SwitchedOff />
    }
    return openScreen(capabilities, "app_tabs", tab, { ...props, cards: <AppCards {...props} />, useCards: <UseCards project={project} app={service.name} /> })
  }

  return (
    <>
      <div className="mb-5 border-b border-border">
        <Tabs
          label="App"
          tabs={tabs.map((item) => ({
            key: item.id, label: item.label, current: segmentOf(item) === tab,
            href: appLink(project.slug, service.name, segmentOf(item), { env: project.environment.slug }),
          }))}
        />
      </div>
      {screen()}
    </>
  )
}

const Note = ({ children }: { children: ReactNode }) => <p className="text-muted-foreground">{children}</p>
const SwitchedOff = () => <Note>This page isn't available.</Note>
