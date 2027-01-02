"use client"

import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useEffect, useRef } from "react"

import { StatusDot } from "@/components/project/status-dot"
import { useStaysCurrent } from "@/components/project/use-refresh-while"
import type { Deployment, Service } from "@/contract/projects"
import { isRunning, stateOf, versionName } from "@/lib/format"
import { appLink } from "@/lib/project-link"

import { DeploymentDetail } from "./deployment-detail"

/** Every deployment of one app beside the chosen one, which comes with its log. */
export function DeploymentList({
  project,
  env,
  app,
  deployments,
  chosen: current,
  canDeploy,
  origin,
}: {
  project: string
  env: string
  app: string
  deployments: Deployment[]
  chosen: Deployment
  /** False for somebody who was only given a look. */
  canDeploy: boolean
  origin: Service["origin"]
}) {
  const detail = useRef<HTMLElement>(null)
  const live = deployments
    .filter((d) => d.liveAt)
    .reduce<Deployment | null>((last, d) => (last && last.liveAt! >= d.liveAt! ? last : d), null)

  // The chosen one reports for itself. Another one that is running needs the page read again.
  useStaysCurrent(deployments.some((d) => d.id !== current.id && isRunning(d)))

  // Without its id in the address, the page would jump to a newer deployment when it is read again.
  // Through the router: it reads the page at the address that it knows, and scrolls when the two differ.
  const router = useRouter()
  const path = usePathname()
  const params = useSearchParams().toString()
  useEffect(() => {
    const address = new URLSearchParams(params)
    if (address.get("id") === current.id) return
    address.set("id", current.id)
    router.replace(`${path}?${address}`, { scroll: false })
  }, [router, path, params, current.id])

  function showDetail() {
    if (matchMedia("(max-width: 820px)").matches) detail.current?.scrollIntoView()
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-7 wide:grid-cols-[minmax(0,300px)_minmax(0,1fr)] wide:gap-8">
      <ul aria-label="Deployments" className="rows-arrive">
        {deployments.map((d) => (
          <li key={d.id}>
            <Link
              href={appLink(project, app, "deployments", { env, id: d.id })}
              scroll={false}
              aria-current={d.id === current.id || undefined}
              onClick={showDetail}
              className="block rounded-lg p-3 hover:bg-accent aria-[current]:bg-selected"
            >
              <div className="flex items-center gap-2 font-medium">
                <StatusDot
                  busy={isRunning(d)}
                  tone={isRunning(d) ? "live" : d.status === "error" ? "error" : d === live ? "ok" : "off"}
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
        deployment={current}
        liveId={live?.id}
        canDeploy={canDeploy}
        origin={origin}
      />
    </div>
  )
}
