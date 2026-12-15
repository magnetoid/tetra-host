"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useRef } from "react"

import { StatusDot } from "@/components/project/status-dot"
import type { Deployment } from "@/contract/projects"
import { isRunning, stateOf, versionName } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import { DeploymentDetail } from "./deployment-detail"

const LOOK_AGAIN = 3000

/** Every deployment of one app beside the chosen one. `deployments` is newest first and not empty. */
export function DeploymentList({
  project,
  env,
  app,
  mainApp,
  deployments,
  chosen,
}: {
  project: string
  env: string
  app: string
  mainApp: string | null
  deployments: Deployment[]
  chosen?: string
}) {
  const router = useRouter()
  const detail = useRef<HTMLElement>(null)
  const current = deployments.find((d) => d.id === chosen) ?? deployments[0]
  const live = deployments
    .filter((d) => d.liveAt)
    .reduce<Deployment | null>((last, d) => (last && last.liveAt! >= d.liveAt! ? last : d), null)

  // The chosen one reports for itself. Another one that is running needs the page read again.
  const otherRuns = deployments.some((d) => d !== current && isRunning(d))
  useEffect(() => {
    if (!otherRuns) return
    const timer = setInterval(() => router.refresh(), LOOK_AGAIN)
    return () => clearInterval(timer)
  }, [otherRuns, router])

  function showDetail() {
    if (matchMedia("(max-width: 820px)").matches) detail.current?.scrollIntoView()
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-7 wide:grid-cols-[minmax(0,300px)_minmax(0,1fr)] wide:gap-8">
      <ul aria-label="Deployments">
        {deployments.map((d) => (
          <li key={d.id}>
            <Link
              href={projectLink(project, "deployments", { env, app, mainApp, id: d.id })}
              scroll={false}
              aria-current={d === current || undefined}
              onClick={showDetail}
              className="block rounded-lg p-3 hover:bg-accent aria-[current]:bg-selected"
            >
              <div className="flex items-center gap-2 font-medium">
                <StatusDot
                  tone={isRunning(d) || d === live ? "live" : d.status === "error" ? "error" : "off"}
                />
                <span className="truncate">{versionName(d)}</span>
              </div>
              <div className="pl-4 text-[13px] text-muted-foreground">{stateOf(d, d === live)}</div>
            </Link>
          </li>
        ))}
      </ul>
      <DeploymentDetail
        key={current.id}
        ref={detail}
        project={project}
        env={env}
        mainApp={mainApp}
        deployment={current}
        liveId={live?.id}
      />
    </div>
  )
}
