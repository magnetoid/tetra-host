import { AppCards } from "@/components/project/app-cards"
import { AppFrame } from "@/components/project/app-frame"
import { UseCards } from "@/components/project/use-cards"
import { SwitchedOff } from "@/components/shell/not-available"
import { openScreen } from "@/lib/open-screen"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; app: string; tab: string }>; searchParams: Promise<Search> }

export default async function AppTabPage({ params, searchParams }: Props) {
  const [{ project, app, tab }, search] = await Promise.all([params, searchParams])
  return (
    <AppFrame slug={decodeURIComponent(project)} app={decodeURIComponent(app)} tab={tab} search={search}>
      {(props, capabilities) =>
        openScreen(capabilities, "app_tabs", tab, {
          ...props, cards: <AppCards {...props} />, useCards: <UseCards project={props.project} app={props.app} />,
        }) ?? <SwitchedOff role={capabilities.person.role} />
      }
    </AppFrame>
  )
}
