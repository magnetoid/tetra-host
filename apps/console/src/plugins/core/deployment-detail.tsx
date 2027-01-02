"use client"

import { useRouter } from "next/navigation"
import { useEffect, useMemo, useState, type Ref } from "react"
import { toast } from "sonner"

import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Alert } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { Deployment } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"
import { isNotFound } from "@/lib/errors"
import { formatSeconds, isRunning, shortCommit, stateOf, versionName } from "@/lib/format"
import { STEPS, buildRows, firstError } from "@/lib/log-lines"

import { LogPanel } from "./log-panel"

const READ_EVERY = 1000

/** One deployment as it happens: its steps, what went wrong, its log and what can be done. */
export function DeploymentDetail({
  project,
  env,
  deployment,
  liveId,
  canDeploy,
  ref,
}: {
  project: string
  env: string
  deployment: Deployment
  /** The version visitors see now, if any. */
  liveId: string | undefined
  canDeploy: boolean
  ref?: Ref<HTMLElement>
}) {
  const router = useRouter()
  const { busy, start } = useDeploymentAction(project)
  const [newer, setNewer] = useState<Deployment | null>(null)
  const [lost, setLost] = useState(false)
  const [gone, setGone] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  // Once the page itself knows how it ended, that is the newest there is.
  const d = newer && isRunning(deployment) ? newer : deployment
  const running = isRunning(d)
  const path = `/console/projects/${encodeURIComponent(project)}/deployments/${d.id}`

  useEffect(() => {
    if (!running) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const read = async () => {
      try {
        const next = await api<Deployment>(path)
        if (stopped) return
        setLost(false)
        setNewer(next)
        if (!isRunning(next)) return router.refresh()
      } catch (error) {
        if (stopped) return
        if (isNotFound(error)) return setGone(true)
        setLost(true)
      }
      timer = setTimeout(read, READ_EVERY)
    }
    timer = setTimeout(read, READ_EVERY)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [running, path, router])

  async function cancel() {
    if (cancelling) return
    setCancelling(true)
    try {
      setNewer(await api<Deployment>(`${path}/cancel`, { method: "POST" }))
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setCancelling(false)
    }
  }

  const live = d.id === liveId || (d !== deployment && d.status === "ready")
  const build = d.steps.find((s) => s.name === "build")
  // Until its image is built. One that waits for its turn has no steps yet, and a rollback builds nothing.
  const canCancel = canDeploy && running && !gone && d.kind !== "rollback" && (!build || build.state === "waiting" || build.state === "running")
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
        {canDeploy && (d.status === "error" || d.status === "cancelled") && (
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
      <Steps deployment={d} />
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
      {lost && running && !gone && (
        <Alert tone="warn" live="alert" className="mb-3">
          Connection lost. Trying again.
        </Alert>
      )}
      <Log key={d.id} deployment={d} />
    </section>
  )
}

function Steps({ deployment: { steps, status } }: { deployment: Deployment }) {
  if (steps.length === 0) return <div className="h-4" />
  const words = {
    done: "",
    running: "Running",
    failed: status === "cancelled" ? "Cancelled" : "Failed",
    waiting: isRunning({ status }) ? "Waiting" : "Not reached",
  }
  const lines = { done: "border-status-ok", running: "border-primary", failed: "border-status-err", waiting: "border-past-quiet" }
  return (
    <ol aria-label="Steps" className="my-[18px] grid auto-cols-fr grid-cols-2 gap-x-1 gap-y-3 wide:grid-flow-col wide:grid-cols-none">
      {steps.map((s) => (
        <li key={s.name} className={cn("border-t-4 pt-2 text-[13px]", lines[s.state])}>
          {STEPS[s.name]}
          <span className="block text-muted-foreground">
            {s.state === "done" ? formatSeconds(s.seconds ?? 0) : words[s.state]}
          </span>
        </li>
      ))}
    </ol>
  )
}

/** The build log, under its steps. When one failed it opens at the first line that says why. */
function Log({ deployment }: { deployment: Deployment }) {
  const rows = useMemo(() => buildRows(deployment), [deployment])
  return (
    <LogPanel
      label="Build log"
      name={`${deployment.app}-build-${shortCommit(deployment.commit) || deployment.id}`}
      rows={rows}
      startAt={firstError(deployment, rows)}
      empty={isRunning(deployment) ? "Nothing is written yet." : "This deployment has no log."}
      className="h-96"
    />
  )
}
