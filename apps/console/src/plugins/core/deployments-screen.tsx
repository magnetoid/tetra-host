import { DeployButton } from "@/components/project/deploy-button"
import { OriginNote } from "@/components/project/origin-note"
import type { Deployment } from "@/contract/projects"
import { api } from "@/lib/api-server"

import type { ProjectScreenProps } from "../registry"
import { DeploymentList } from "./deployment-list"

export async function DeploymentsScreen({ project, app, searchParams }: ProjectScreenProps) {
  const { slug, environment, services, mainApp } = project
  const service = services.find((s) => s.kind === "app" && s.name === app)
  if (!service) return null
  if (service.origin !== "git") return <OriginNote origin={service.origin} />
  const env = environment.slug
  const deployments = await api<Deployment[]>(
    `/console/projects/${encodeURIComponent(slug)}/deployments?${new URLSearchParams({ env, app: service.name })}`,
  )
  if (deployments.length === 0) {
    return (
      <section className="py-2">
        <h2 className="text-base font-semibold">Nothing deployed yet</h2>
        <p className="mt-1 mb-4 wrap-anywhere text-muted-foreground">The first deployment puts {service.name} online.</p>
        <DeployButton project={slug} env={env} app={service.name} mainApp={mainApp} label="Deploy" />
      </section>
    )
  }
  return (
    <DeploymentList
      project={slug}
      env={env}
      app={service.name}
      mainApp={mainApp}
      deployments={deployments}
      chosen={searchParams.id}
    />
  )
}
