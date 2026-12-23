import { ProjectFrame } from "@/components/project/project-frame"
import { SwitchedOff } from "@/components/shell/not-available"
import { openScreen } from "@/lib/open-screen"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; tab: string; id: string }>; searchParams: Promise<Search> }

/** One service's page, such as a database's: `tab` is the segment of a plugin's service page. */
export default async function ServicePage({ params, searchParams }: Props) {
  const [{ project, tab, id }, search] = await Promise.all([params, searchParams])
  return (
    <ProjectFrame slug={decodeURIComponent(project)} tab={tab} page={decodeURIComponent(id)} search={search}>
      {(props, capabilities) =>
        openScreen(capabilities, "service_pages", tab, { ...props, id: decodeURIComponent(id) }) ?? (
          <SwitchedOff role={capabilities.person.role} />
        )
      }
    </ProjectFrame>
  )
}
