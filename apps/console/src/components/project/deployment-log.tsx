"use client"

import { useMemo } from "react"

import type { Deployment } from "@/contract/projects"
import { cn } from "@/lib/cn"
import { formatSeconds, isRunning, shortCommit } from "@/lib/format"
import { STEPS, buildRows, firstError } from "@/lib/log-lines"

import { LogPanel } from "./log-panel"

export function DeploymentSteps({ deployment: { steps, status } }: { deployment: Deployment }) {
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

/** What a deployment wrote, under its steps. When one failed it opens at the first line that says why. */
export function DeploymentLog({ deployment, label, className, inWindow }: {
  deployment: Deployment
  label: "Build log" | "Installation log"
  className: string
  inWindow?: boolean
}) {
  const rows = useMemo(() => buildRows(deployment), [deployment])
  return (
    <LogPanel
      label={label}
      name={`${deployment.app}-${label === "Build log" ? "build" : "installation"}-${shortCommit(deployment.commit) || deployment.id}`}
      rows={rows}
      startAt={firstError(deployment, rows)}
      empty={isRunning(deployment) ? "Nothing is written yet." : "This deployment has no log."}
      className={className}
      inWindow={inWindow}
    />
  )
}
