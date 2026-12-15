import type { ReactNode } from "react"

import { NotAvailable, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import type { Capabilities } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { findItem, getCapabilities } from "@/lib/capabilities"
import { isNotFound, NotBuiltError } from "@/lib/errors"
import { projectLink } from "@/lib/project-link"
import type { ProjectScreenProps } from "@/plugins/registry"

import { AddApp } from "./add-app"
import { ProjectHeader } from "./project-header"
import { ProjectsNotBuilt } from "./projects-not-built"

/** Tabs that show one app at a time. */
const APP_TABS = new Set(["deployments", "logs", "variables", "settings"])

export type Search = Record<string, string | string[] | undefined>

const read = (slug: string, env?: string) =>
  api<ProjectDetail>(`/console/projects/${encodeURIComponent(slug)}${env ? `?env=${encodeURIComponent(env)}` : ""}`)

type Found = ProjectDetail | { missing: "everything" } | { missing: "project" | "environment"; reason: string }

async function find(slug: string, env?: string): Promise<Found> {
  try {
    return await read(slug, env)
  } catch (error) {
    if (error instanceof NotBuiltError) return { missing: "everything" }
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
  search,
  children,
}: {
  slug: string
  tab: string
  section?: string
  search: Search
  children: (props: ProjectScreenProps, capabilities: Capabilities) => ReactNode
}) {
  const searchParams = Object.fromEntries(
    Object.entries(search).map(([name, value]) => [name, Array.isArray(value) ? value[0] : value]),
  )
  const path = section ? `${tab}/${section}` : tab
  const [capabilities, project] = await Promise.all([getCapabilities(), find(slug, searchParams.env)])
  if ("missing" in project) {
    if (project.missing === "everything") {
      return (
        <Page>
          <ProjectsNotBuilt />
        </Page>
      )
    }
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
  const picksApp = APP_TABS.has(tab)
  const needsApp = picksApp && tab !== "settings" && !app
  return (
    <>
      <ProjectHeader
        project={project}
        tabs={capabilities.items.project_tabs}
        tab={tab}
        path={path}
        app={app}
        picksApp={picksApp}
      />
      <Page>
        {!findItem(capabilities, "project_tabs", tab) ? (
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
