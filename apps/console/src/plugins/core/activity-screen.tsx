import { ScrollText } from "lucide-react"
import Link from "next/link"

import { PageHeader } from "@/components/shell/page-header"
import { Empty } from "@/components/ui/empty"
import { LinkMenu } from "@/components/ui/link-menu"
import type { ProjectDetail, ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { appLink } from "@/lib/project-link"

import type { MenuScreenProps } from "../registry"
import { ActivityViews } from "./activity-views"
import { AppLog } from "./app-log"
import { Changes } from "./changes"

const logOf = (project: string) => `/activity?${new URLSearchParams({ view: "log", project })}`

export async function ActivityScreen({ searchParams }: MenuScreenProps) {
  const log = searchParams.view === "log"
  return (
    <>
      <PageHeader title="Activity" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
        <ActivityViews
          views={[
            { label: "Changes", href: "/activity", current: !log },
            { label: "App log", href: "/activity?view=log", current: log },
          ]}
        />
        {log ? <LogOfProject slug={searchParams.project} /> : (
          <>
            <p className="text-muted-foreground">What changed in your team, and who changed it.</p>
            <Changes />
          </>
        )}
      </div>
    </>
  )
}

/** The log of a project's main app in production. Each app's own page has its log too. */
async function LogOfProject({ slug }: { slug?: string }) {
  const projects = await api<ProjectSummary[]>("/console/projects")
  const chosen = projects.find((p) => p.slug === slug)
  const project = chosen && (await api<ProjectDetail>(`/console/projects/${encodeURIComponent(chosen.slug)}`))
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <LinkMenu
          label="Project"
          none="Choose a project"
          options={projects.map((p) => ({ label: p.name, href: logOf(p.slug), current: p === chosen }))}
        />
        {project?.mainApp && (
          <Link href={appLink(project.slug, project.mainApp, "logs")} className="text-link hover:underline">Open in the project</Link>
        )}
      </div>
      {!project ? (
        <Empty icon={ScrollText} title="Whose log do you want to see?">Choose a project above.</Empty>
      ) : !project.mainApp ? (
        <Empty icon={ScrollText} title="No app yet">{`${project.name} has no app, so there is no log.`}</Empty>
      ) : (
        <AppLog project={project} app={project.mainApp} />
      )}
    </>
  )
}
