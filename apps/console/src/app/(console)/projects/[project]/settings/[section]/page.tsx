import { ProjectFrame } from "@/components/project/project-frame"
import { SwitchedOff } from "@/components/shell/not-available"
import { Sections } from "@/components/shell/side-nav"
import { openScreen } from "@/lib/open-screen"
import { projectLink } from "@/lib/project-link"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; section: string }>; searchParams: Promise<Search> }

export default async function ProjectSettingsPage({ params, searchParams }: Props) {
  const [{ project: slug, section }, search] = await Promise.all([params, searchParams])
  return (
    <ProjectFrame slug={decodeURIComponent(slug)} tab="settings" section={section} search={search}>
      {(props, capabilities) => {
        const screen = openScreen(capabilities, "project_settings", section, props)
        if (!screen) return <SwitchedOff role={capabilities.person.role} />
        const { slug, environment } = props.project
        return (
          <Sections
            label="Project settings"
            items={capabilities.items.project_settings}
            current={section}
            hrefFor={(segment) => projectLink(slug, `settings/${segment}`, { env: environment.slug })}
          >
            {screen}
          </Sections>
        )
      }}
    </ProjectFrame>
  )
}
