import { redirect } from "next/navigation"
import type { ReactNode } from "react"

import { NotAvailable, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { segmentOf, type Capabilities } from "@/contract/plugins"
import { findItem, getCapabilities, inProject, newServices } from "@/lib/capabilities"
import { findProject } from "@/lib/find-project"
import { oldAppAddress } from "@/lib/old-app-address"
import { projectLink } from "@/lib/project-link"
import { firstOfEach, type Search } from "@/lib/search"
import type { ProjectScreenProps } from "@/plugins/registry"

import { ProjectHeader } from "./project-header"

/** Finds the project and environment in the address and draws the header around a tab. */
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
  const [all, project] = await Promise.all([getCapabilities(), findProject(slug, searchParams.env)])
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
  const capabilities = inProject(all, project)
  const tabs = capabilities.items.project_tabs
  // Somebody who was given only its mail has no Overview, which is where every link to a project leads.
  if (path === "overview" && !page && !findItem(capabilities, "project_tabs", tab) && tabs.length > 0) {
    redirect(projectLink(slug, segmentOf(tabs[0])))
  }
  const moved = page ? null : oldAppAddress(path, project, searchParams)
  if (moved) redirect(moved)
  const asked = project.services.find((s) => s.kind === "app" && s.name === searchParams.app)
  const app = asked?.name ?? project.mainApp
  return (
    <>
      <ProjectHeader
        project={project}
        tabs={tabs}
        tab={page ? "overview" : tab}
        path={path}
        newItems={newServices(capabilities, project)}
        pages={capabilities.items.service_pages}
      />
      <Page underTabs>
        {!findItem(capabilities, page ? "service_pages" : "project_tabs", tab) ? (
          <SwitchedOff role={capabilities.person.role} />
        ) : (
          children({ project, app, searchParams }, capabilities)
        )}
      </Page>
    </>
  )
}
