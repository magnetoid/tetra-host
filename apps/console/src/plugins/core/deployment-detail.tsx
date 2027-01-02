"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useState, type Ref } from "react"
import { toast } from "sonner"

import { DeploymentLog, DeploymentSteps } from "@/components/project/deployment-log"
import { deploymentPath, useDeployment } from "@/components/project/use-deployment"
import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Alert } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { Deployment, Service } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { shortCommit, stateOf, versionName } from "@/lib/format"

/** One deployment as it happens: its steps, what went wrong, its log and what can be done. */
export function DeploymentDetail({
  project,
  env,
  deployment,
  liveId,
  canDeploy,
  origin,
  ref,
}: {
  project: string
  env: string
  deployment: Deployment
  /** The version visitors see now, if any. */
  liveId: string | undefined
  /** False for somebody who was only given a look. */
  canDeploy: boolean
  /** Only an app from Git can be deployed again or cancelled here. */
  origin: Service["origin"]
  ref?: Ref<HTMLElement>
}) {
  const router = useRouter()
  const { busy, start } = useDeploymentAction(project)
  const [cancelling, setCancelling] = useState(false)
  const followed = useDeployment(project, deployment.id, deployment, () => router.refresh())
  const { running, lost, gone, setNewer } = followed
  const d = followed.deployment ?? deployment

  async function cancel() {
    if (cancelling) return
    setCancelling(true)
    try {
      setNewer(await api<Deployment>(`${deploymentPath(project, d.id)}/cancel`, { method: "POST" }))
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setCancelling(false)
    }
  }

  const live = d.id === liveId || (d !== deployment && d.status === "ready")
  const build = d.steps.find((s) => s.name === "build")
  const canDeployAgain = canDeploy && origin === "git"
  // Until its image is built. One that waits for its turn has no steps yet, and a rollback builds nothing.
  const canCancel = canDeployAgain && running && !gone && d.kind !== "rollback" && (!build || build.state === "waiting" || build.state === "running")
  const from = [d.branch && `${d.branch} branch`, d.commit && `commit ${shortCommit(d.commit)}`, d.author && `by ${d.author}`]
  return (
    <section ref={ref} aria-label="Chosen deployment" className="min-w-0 scroll-mt-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-[1_1_200px]">
          <h2 className="text-base font-semibold wrap-anywhere">{versionName(d)}</h2>
          <p className="text-[13px] text-muted-foreground wrap-anywhere">{from.filter(Boolean).join(", ")}</p>
          <p role="status" className="mt-1.5">
            <Badge tone={running || live ? "live" : d.status === "error" ? "error" : "off"}>{stateOf(d, live)}</Badge>
          </p>
        </div>
        {canCancel && (
          <Button disabled={cancelling} onClick={cancel}>
            Cancel
          </Button>
        )}
        {canDeploy && origin === "template" && d.status === "error" && !liveId && (
          <Button asChild><Link href={`/marketplace?${new URLSearchParams({ project, ...(env !== "production" && { env }) })}`}>Install it again</Link></Button>
        )}
        {canDeployAgain && (d.status === "error" || d.status === "cancelled") && (
          <Button disabled={busy} onClick={() => start("deploy", { env, app: d.app, commit: d.commit }, env)}>
            Try again
          </Button>
        )}
        {canDeploy && !live && d.canRollBack && (
          <Button disabled={busy} onClick={() => start(`deployments/${d.id}/rollback`, {}, env)}>
            Roll back to this version
          </Button>
        )}
      </div>
      <DeploymentSteps deployment={d} />
      {d.failure && (
        <Alert tone="error" title={d.failure.title} className="mb-4">
          {d.failure.advice}{" "}
          {!liveId
            ? "Nothing is online yet."
            : live
            ? env === "production" ? "It stays up, so visitors see this version." : "It stays up."
            : d.steps.some((s) => s.name === "live" && s.state === "failed")
            ? "The old version may have stopped. Open the site to check."
            : env === "production" ? "Visitors still see the old version." : "The old version is still running."}
        </Alert>
      )}
      {gone && (
        <Alert tone="warn" live="alert" className="mb-3">
          This deployment no longer exists. Its app may have been removed.
        </Alert>
      )}
      {lost && (
        <Alert tone="warn" live="alert" className="mb-3">
          Connection lost. Trying again.
        </Alert>
      )}
      <DeploymentLog key={d.id} deployment={d} label={origin === "template" ? "Installation log" : "Build log"} className="h-96" />
    </section>
  )
}
