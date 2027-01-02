import type { ProjectAddresses } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"

import type { AppScreenProps } from "../registry"
import { AppAddresses } from "./app-addresses"
import { RoutingNotice } from "./routing-notice"

/** The own addresses of one app. */
export async function AppDomains({ project, app }: AppScreenProps) {
  const env = project.environment.slug
  const [data, capabilities] = await Promise.all([
    api<ProjectAddresses>(`/console/projects/${encodeURIComponent(project.slug)}/domains?${new URLSearchParams({ env, app })}`),
    getCapabilities(),
  ])
  return (
    <>
      {!isLimited(capabilities) && <RoutingNotice />}
      <AppAddresses key={`${env} ${app}`} project={project.slug} env={env} initial={data} />
    </>
  )
}
