import { OverviewCards } from "@/components/project/overview-cards"
import { AllPluginServices, pluginCards } from "@/components/project/plugin-services"
import { ProjectFrame } from "@/components/project/project-frame"
import { SwitchedOff } from "@/components/shell/not-available"
import { openScreen } from "@/lib/open-screen"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; tab: string }>; searchParams: Promise<Search> }

export default async function TabPage({ params, searchParams }: Props) {
  const [{ project, tab }, search] = await Promise.all([params, searchParams])
  return (
    <ProjectFrame slug={decodeURIComponent(project)} tab={tab} search={search}>
      {(props, capabilities) =>
        openScreen(capabilities, "project_tabs", tab, {
          ...props,
          cards: <OverviewCards {...props} />,
          pluginServices: <AllPluginServices project={props.project} />,
          pluginCards: tab === "overview" ? pluginCards(capabilities, props.project) : [],
        }) ?? <SwitchedOff role={capabilities.person.role} />
      }
    </ProjectFrame>
  )
}
