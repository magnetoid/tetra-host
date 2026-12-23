import { AddApp } from "@/components/project/add-app"
import { OriginNote } from "@/components/project/origin-note"
import { ProjectFrame } from "@/components/project/project-frame"
import { SwitchedOff } from "@/components/shell/not-available"
import { Sections } from "@/components/shell/side-nav"
import { segmentOf, type Item } from "@/contract/plugins"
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
        const { project, app } = props
        const origin = project.services.find((s) => s.kind === "app" && s.name === app)?.origin ?? null
        const items = capabilities.items.project_settings
        const fits = (item: Item) => !item.for_git_apps || origin === "git"
        const content = items.filter(fits).some((item) => segmentOf(item) === section) ? (
          screen
        ) : app ? (
          <OriginNote origin={origin} />
        ) : (
          <AddApp project={project} newItems={capabilities.items.new_items} />
        )
        return (
          <Sections
            label="Project settings"
            items={items.filter(fits)}
            current={section}
            hrefFor={(segment) =>
              projectLink(project.slug, `settings/${segment}`, {
                env: project.environment.slug,
                app,
                mainApp: project.mainApp,
              })
            }
          >
            {content}
          </Sections>
        )
      }}
    </ProjectFrame>
  )
}
