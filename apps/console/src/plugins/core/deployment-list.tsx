"use client"

import Link from "next/link"
import { useRef } from "react"

import { StatusDot } from "@/components/project/status-dot"
import { useRefreshWhile } from "@/components/project/use-refresh-while"
import type { Deployment } from "@/contract/projects"
import { isRunning, stateOf, versionName } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import { DeploymentDetail } from "./deployment-detail"

/** Every deployment of one app beside the chosen one, which comes with its log. */
export function DeploymentList({
  project,
  env,
  app,
  mainApp,
  deployments,
  chosen: current,
}: {
  project: string
  env: string
  app: string
  mainApp: string | null
  deployments: Deployment[]
  chosen: Deployment
}) {
  const detail = useRef<HTMLElement>(null)
  const live = deployments
    .filter((d) => d.liveAt)
    .reduce<Deployment | null>((last, d) => (last && last.liveAt! >= d.liveAt! ? last : d), null)

  // The chosen one reports for itself. Another one that is running needs the page read again.
  const otherRuns = deployments.some((d) => d.id !== current.id && isRunning(d))
  useRefreshWhile(otherRuns)

  function showDetail() {
    if (matchMedia("(max-width: 820px)").matches) detail.current?.scrollIntoView()
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-7 wide:grid-cols-[minmax(0,300px)_minmax(0,1fr)] wide:gap-8">
      <ul aria-label="Deployments" className="rows-arrive">
        {deployments.map((d) => (
          <li key={d.id}>
            <Link
              href={projectLink(project, "deployments", { env, app, mainApp, id: d.id })}
              scroll={false}
              aria-current={d.id === current.id || undefined}
              onClick={showDetail}
              className="block rounded-lg p-3 hover:bg-accent aria-[current]:bg-selected"
            >
              <div className="flex items-center gap-2 font-medium">
                <StatusDot
                  busy={isRunning(d)}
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
