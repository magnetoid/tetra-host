import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { ActivityViews } from "./activity-views"
import { AppLog } from "./app-log"
import { Changes } from "./changes"

/** What the app writes, or what people changed in the project. */
export async function ProjectActivityScreen({ project, app, searchParams }: ProjectScreenProps) {
  if (!app) return <Changes project={project.slug} />
  const changes = searchParams.view === "changes"
  const place = { env: project.environment.slug, app, mainApp: project.mainApp }
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <ActivityViews
        views={[
          { label: "App log", href: projectLink(project.slug, "activity", place), current: !changes },
          { label: "Changes", href: projectLink(project.slug, "activity", { ...place, view: "changes" }), current: changes },
        ]}
      />
      {changes ? (
        <Changes project={project.slug} />
      ) : (
        <AppLog project={project} app={app} level={searchParams.level === "error" ? "error" : "all"} />
      )}
    </div>
  )
}
