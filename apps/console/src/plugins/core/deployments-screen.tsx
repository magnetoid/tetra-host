import { Rocket } from "lucide-react"

import { DeployButton } from "@/components/project/deploy-button"
import { Empty } from "@/components/ui/empty"
import type { Deployment } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { isNotFound } from "@/lib/errors"

import type { AppScreenProps } from "../registry"
import { DeploymentList } from "./deployment-list"

export async function DeploymentsScreen({ project, service, searchParams }: AppScreenProps) {
  const { slug, environment } = project
  const env = environment.slug
  const path = `/console/projects/${encodeURIComponent(slug)}/deployments`
  const [deployments, capabilities] = await Promise.all([
    api<Deployment[]>(`${path}?${new URLSearchParams({ env, app: service.name })}`), getCapabilities(),
  ])
  const canDeploy = !isLimited(capabilities)
  if (deployments.length === 0) {
    return (
      <Empty
        icon={Rocket} title="Nothing deployed yet"
        action={canDeploy && service.origin === "git" && <DeployButton project={slug} env={env} app={service.name} label="Deploy" />}
      >
        The first deployment puts {service.name} online.
      </Empty>
    )
  }
  // The list has no logs. One that was asked for can also be older than the list goes back.
  const read = (id: string) => api<Deployment>(`${path}/${encodeURIComponent(id)}`)
  const asked = searchParams.id
  const chosen =
    (asked &&
      (await read(asked).catch((error) => {
        if (isNotFound(error)) return null
        throw error
      }))) ||
    (await read(deployments[0].id))
  return (
    <DeploymentList
      project={slug}
      env={env}
      app={service.name}
      deployments={deployments}
      chosen={chosen}
      canDeploy={canDeploy}
      origin={service.origin}
    />
  )
}
