import type { ReactNode } from "react"

import { NotAvailable, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { findItem, getCapabilities } from "@/lib/capabilities"
import { isNotFound } from "@/lib/errors"
import { projectLink } from "@/lib/project-link"
import { firstOfEach, type Search } from "@/lib/search"
import type { ProjectScreenProps } from "@/plugins/registry"

import { AddApp } from "./add-app"
import { ProjectHeader } from "./project-header"

/** Tabs that show one app at a time. */
const APP_TABS = new Set(["deployments", "activity", "variables", "settings"])

const read = (slug: string, env?: string) =>
  api<ProjectDetail>(`/console/projects/${encodeURIComponent(slug)}${env ? `?env=${encodeURIComponent(env)}` : ""}`)

type Found = ProjectDetail | { missing: "project" | "environment"; reason: string }

async function find(slug: string, env?: string): Promise<Found> {
  try {
    return await read(slug, env)
  } catch (error) {
    if (!isNotFound(error)) throw error
    const projectExists = env !== undefined && (await read(slug).then(() => true, () => false))
    return projectExists
      ? { missing: "environment", reason: error.message }
      : { missing: "project", reason: "Project not found." }
  }
}

/** Finds the project, environment and app in the address and draws the header around a tab. */
export async function ProjectFrame({
  slug,
  tab,
  section,
  page,
  search,
  children,
}: {
  slug: string
  tab: string
  section?: string
  /** A service's own page, at `{tab}/{page}`. `tab` is then a service page's segment, not a tab. */
  page?: string
  search: Search
  children: (props: ProjectScreenProps, capabilities: Capabilities) => ReactNode
}) {
  const searchParams = firstOfEach(search)
  const path = page ? "overview" : section ? `${tab}/${section}` : tab
  const [capabilities, project] = await Promise.all([getCapabilities(), find(slug, searchParams.env)])
  if ("missing" in project) {
    return (
      <Page>
        <NotAvailable
          what={project.reason}
          back={
            project.missing === "environment"
              ? { href: projectLink(slug, path), label: "Go to Production" }
              : { href: "/projects", label: "Go to Projects" }
          }
        />
      </Page>
    )
  }
  const asked = project.services.find((s) => s.kind === "app" && s.name === searchParams.app)
  const app = asked?.name ?? project.mainApp
  // Changes are the whole project's, so there is no app to pick, and none is needed.
  const view = tab === "activity" && searchParams.view === "changes" ? "changes" : undefined
  const picksApp = !page && APP_TABS.has(tab) && !view
  const needsApp = picksApp && tab !== "settings" && tab !== "activity" && !app
  return (
    <>
      <ProjectHeader
        project={project}
        tabs={capabilities.items.project_tabs}
        tab={page ? "overview" : tab}
        path={path}
        view={view}
        app={app}
        picksApp={picksApp}
      />
      <Page underTabs>
        {!findItem(capabilities, page ? "service_pages" : "project_tabs", tab) ? (
          <SwitchedOff role={capabilities.person.role} />
        ) : needsApp ? (
          <AddApp project={project} newItems={capabilities.items.new_items} />
        ) : (
          children({ project, app, searchParams }, capabilities)
        )}
      </Page>
    </>
  )
}
