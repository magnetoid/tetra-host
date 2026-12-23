"use client"

import { useRouter } from "next/navigation"
import { useEffect, useRef, useState, type Ref } from "react"
import { toast } from "sonner"

import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { Deployment, StepName } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"
import { isNotFound } from "@/lib/errors"
import { formatSeconds, isRunning, shortCommit, stateOf, versionName } from "@/lib/format"

const STEPS: Record<StepName, string> = { code: "Get code", build: "Build", health: "Health check", live: "Go live" }
const READ_EVERY = 1000

/** One deployment as it happens: its steps, what went wrong, its log and what can be done. */
export function DeploymentDetail({
  project,
  env,
  mainApp,
  deployment,
  liveId,
  ref,
}: {
  project: string
  env: string
  mainApp: string | null
  deployment: Deployment
  /** The version visitors see now, if any. */
  liveId: string | undefined
  ref?: Ref<HTMLElement>
}) {
  const router = useRouter()
  const { busy, start } = useDeploymentAction(project, mainApp)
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
  const canCancel = running && !gone && (build?.state === "waiting" || build?.state === "running")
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
        {(d.status === "error" || d.status === "cancelled") && (
          <Button disabled={busy} onClick={() => start("deploy", { env, app: d.app, commit: d.commit }, env)}>
            Try again
          </Button>
        )}
        {!live && d.canRollBack && (
          <Button disabled={busy} onClick={() => start(`deployments/${d.id}/rollback`, {}, env)}>
            Roll back to this version
          </Button>
        )}
      </div>
      <Steps deployment={d} />
      {d.failure && (
        <div className="mb-4 rounded-lg bg-status-err-soft px-3.5 py-2.5">
          <p className="font-medium">{d.failure.title}</p>
          <p>
            {d.failure.advice}{" "}
            {!liveId
              ? "Nothing is online yet."
              : d.steps.some((s) => s.name === "live" && s.state === "failed")
              ? "The old version may have stopped. Open the site to check."
              : env === "production" ? "Visitors still see the old version." : "The old version is still running."}
          </p>
        </div>
      )}
      {gone && (
        <p role="alert" className="mb-3 text-status-warn">
          This deployment no longer exists. Its app may have been removed.
        </p>
      )}
      {lost && running && !gone && (
        <p role="alert" className="mb-3 text-status-warn">
          Connection lost. Trying again.
        </p>
      )}
      <Log text={d.log} />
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

function Log({ text }: { text: string }) {
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  useEffect(() => {
    if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight
  }, [text])
  return (
    <div
      ref={box}
      role="region"
      aria-label="Build log"
      tabIndex={0}
      onScroll={({ currentTarget: el }) => {
        follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
      }}
      className="h-80 overflow-auto rounded-lg bg-code p-4 font-mono text-[12.5px] leading-[1.7] wrap-anywhere whitespace-pre-wrap text-code-foreground"
    >
      {text}
    </div>
  )
}
