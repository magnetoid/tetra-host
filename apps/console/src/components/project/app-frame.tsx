import { redirect } from "next/navigation"
import type { ReactNode } from "react"

import { NotAvailable, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { segmentOf, type Capabilities } from "@/contract/plugins"
import { findItem, fitsApp, getCapabilities, inProject, rightsIn } from "@/lib/capabilities"
import { findProject } from "@/lib/find-project"
import { appLink, projectLink } from "@/lib/project-link"
import { firstOfEach, type Search } from "@/lib/search"
import type { AppScreenProps } from "@/plugins/registry"

import { AppHeader } from "./app-header"
import { OriginNote } from "./origin-note"

/** Finds the app in the address and draws its header around a tab. Without `tab` it leads to the first one. */
export async function AppFrame({
  slug,
  app,
  tab,
  search,
  children,
}: {
  slug: string
  app: string
  tab?: string
  search: Search
  children?: (props: AppScreenProps, capabilities: Capabilities) => ReactNode
}) {
  const searchParams = firstOfEach(search)
  const [all, project] = await Promise.all([getCapabilities(), findProject(slug, searchParams.env)])
  if ("missing" in project) {
    return (
      <Page>
        <NotAvailable
          what={project.reason}
          back={
            project.missing === "environment"
              ? { href: projectLink(slug, "overview"), label: "Go to Production" }
              : { href: "/projects", label: "Go to Projects" }
          }
        />
      </Page>
    )
  }
  const capabilities = inProject(all, project)
  const env = project.environment.slug
  const service = project.services.find((s) => s.kind === "app" && s.name === app)
  if (!service) {
    return (
      <Page>
        <NotAvailable
          what="App not found."
          back={{ href: projectLink(slug, "overview", { env }), label: `Go to ${project.name}` }}
        />
      </Page>
    )
  }
  const tabs = capabilities.items.app_tabs.filter((item) => fitsApp(item, service))
  if (!tab) redirect(appLink(slug, app, segmentOf(tabs[0]), { env }))
  const item = findItem(capabilities, "app_tabs", tab)
  return (
    <>
      <AppHeader
        project={project} service={service} tabs={tabs} tab={tab} rights={rightsIn(capabilities, project)}
      />
      <Page underTabs>
        {!item ? (
          <SwitchedOff role={capabilities.person.role} />
        ) : !fitsApp(item, service) ? (
          <OriginNote origin={service.origin} />
        ) : (
          children?.({ project, app, service, searchParams }, capabilities)
        )}
      </Page>
    </>
  )
}
