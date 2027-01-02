"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { DeploymentLog, DeploymentSteps } from "@/components/project/deployment-log"
import { useDeployment } from "@/components/project/use-deployment"
import { Alert, Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import type { Deployment } from "@/contract/projects"
import type { AppInstalled } from "@/contract/templates"
import { api, reasonOf } from "@/lib/api-client"
import { formatSeconds } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

/** What was asked for, and what the panel answered. */
export type Begun = {
  app: { slug: string; name: string; domain: string | null }
  answer: AppInstalled
  project: string
  env: string
}

/** An installation as it happens: its steps, all that Docker writes, and how it ended. */
export function InstallProgress({ title, begun, onAgain }: { title: string; begun: Begun; onAgain: (next: Begun) => void }) {
  const { app, answer, project, env } = begun
  const { deployment, lost, gone } = useDeployment(project, answer.deployment_id, null)
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<unknown>(null)
  const status = deployment?.status ?? "building"
  const ended = status === "ready" || status === "error"
  const passed = useSeconds(!ended && !gone)

  async function again() {
    setAsking(true)
    setProblem(null)
    try {
      // Its project is there by now, also when it was made for this.
      const body = { ...app, wait: false, environment_id: answer.environment_id }
      onAgain({ ...begun, answer: await api<AppInstalled>("/apps/install", { method: "POST", body }) })
    } catch (error) {
      setProblem(error)
      setAsking(false)
    }
  }

  const noted = deployment && status === "ready" ? noteIn(deployment) : null
  return (
    <div className="grid grid-cols-[minmax(0,1fr)]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <p role="status" className="font-medium wrap-anywhere">
          {status === "ready" ? `${title} is installed.` : status === "error" ? `${title} couldn't be installed.` : gone ? `${title} isn't here anymore.` : `Installing ${title}…`}
        </p>
        <p className="text-[13px] text-muted-foreground tabular-nums">{formatSeconds(ended ? deployment?.seconds ?? passed : passed)}</p>
      </div>
      {deployment ? <DeploymentSteps deployment={deployment} /> : <div className="h-[18px]" />}
      {deployment?.failure && (
        <Alert tone="error" title={deployment.failure.title} className="mb-4">{deployment.failure.advice}</Alert>
      )}
      {noted && <Alert tone="warn" className="mb-4">{noted}</Alert>}
      {gone && <Alert tone="warn" live="alert" className="mb-4">Somebody may have removed the app while it was installed.</Alert>}
      {lost && <Alert tone="warn" live="alert" className="mb-4">Connection lost. Trying again.</Alert>}
      {deployment && <DeploymentLog deployment={deployment} label="Installation log" className="h-64" inWindow />}
      {problem !== null && <Problem className="mt-4">{reasonOf(problem)}</Problem>}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        {status === "error" && <Button variant="primary" disabled={asking} onClick={again}>Try again</Button>}
        {status === "ready" && answer.domain && (
          <Button asChild variant="primary">
            <a href={`https://${answer.domain}`} target="_blank" rel="noreferrer">Open {title}</a>
          </Button>
        )}
        <Button asChild variant={status === "ready" && !answer.domain ? "primary" : "secondary"}>
          <Link href={projectLink(project, "overview", { env })}>Open project</Link>
        </Button>
        {!ended && !gone && <p className="text-[13px] text-muted-foreground">You can close this window. The installation goes on.</p>}
      </div>
    </div>
  )
}

/** What the panel noted when it looked whether the app runs, such as that it is still starting. */
function noteIn({ log, steps }: Deployment): string | null {
  const from = steps.find((s) => s.name === "check")?.line ?? null
  const notes = from === null ? [] : log.split("\n").slice(from).filter((line) => line.startsWith("! "))
  return notes.map((line) => line.slice(2)).join(" ") || null
}

/** How long this is on the screen. The server's clock may not be the one here. */
function useSeconds(counting: boolean): number {
  const [began] = useState(Date.now)
  const [now, setNow] = useState(began)
  useEffect(() => {
    if (!counting) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [counting])
  return Math.round((now - began) / 1000)
}
