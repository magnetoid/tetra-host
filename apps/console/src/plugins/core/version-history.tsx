"use client"

import Link from "next/link"
import { useState, type ReactNode } from "react"

import { BandDates, VersionBand } from "@/components/project/version-band"
import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import type { Deployment } from "@/contract/projects"
import { bandStart } from "@/lib/band"
import { formatDay, versionName } from "@/lib/format"
import { appLink } from "@/lib/project-link"

/** The band of versions, and what can be done with the chosen one. */
export function VersionHistory({
  project,
  env,
  app,
  deployments,
  fromGit,
  canDeploy,
  now,
}: {
  project: string
  env: string
  app: string
  deployments: Deployment[]
  fromGit: boolean
  canDeploy: boolean
  now: string
}) {
  const [chosen, setChosen] = useState<string[]>([])
  const { busy, start } = useDeploymentAction(project)
  const today = new Date(now)
  const link = (id?: string) => appLink(project, app, "deployments", { env, id })

  const versions = deployments.filter((d) => d.liveAt).sort((a, b) => b.liveAt!.localeCompare(a.liveAt!))
  const live = versions[0]

  function details(): { title: string; text: string; action?: ReactNode } | null {
    const d = deployments.find((x) => x.id === chosen[0])
    if (!d) return null
    if (chosen.length > 1) {
      const what = d.liveAt ? "versions" : "deployments"
      return {
        title: `${chosen.length} ${what}`,
        text: d.liveAt
          ? "They followed each other too quickly to show one by one."
          : "They failed close together and never reached visitors.",
        action: <Button asChild><Link href={link()}>See these {what}</Link></Button>,
      }
    }
    const title = versionName(d)
    if (!d.liveAt) {
      return {
        title,
        text: `Failed on ${formatDay(d.createdAt)}. It never reached visitors.`,
        action: <Button asChild><Link href={link(d.id)}>See what went wrong</Link></Button>,
      }
    }
    if (d === live) {
      const failed = d.status === "error" ? " It didn't answer when it took over." : ""
      return { title, text: `Live since ${formatDay(d.liveAt)}.${failed}` }
    }
    const period = `Live from ${formatDay(d.liveAt)} to ${formatDay(versions[versions.indexOf(d) - 1].liveAt!)}.`
    if (!fromGit || !canDeploy) return { title, text: period }
    if (d.commit === live.commit) return { title, text: `${period} The same version is live now.` }
    if (d.canRollBack) {
      return {
        title,
        text: period,
        action: (
          <Button disabled={busy} onClick={() => start(`deployments/${d.id}/rollback`, {}, env)}>
            Roll back to this version
          </Button>
        ),
      }
    }
    return {
      title,
      text: `${period} Its image is no longer kept.`,
      action: (
        <Button disabled={busy} onClick={() => start("deploy", { env, app, commit: d.commit }, env)}>
          Build this commit again
        </Button>
      ),
    }
  }

  const shown = details()
  return (
    <Card>
      <h2 className="mb-5 text-base font-semibold">Last 30 days</h2>
      <VersionBand deployments={deployments} now={today} size="large" selected={chosen[0]} onSelect={setChosen} />
      <div className="mt-2">
        <BandDates from={bandStart(today)} />
      </div>
      <div aria-live="polite" className="mt-4 flex min-h-11 flex-wrap items-center gap-x-4 gap-y-2">
        {shown ? (
          <>
            <div className="min-w-0 flex-[1_1_200px]">
              <div className="truncate font-medium">{shown.title}</div>
              <div className="text-[13px] text-muted-foreground">{shown.text}</div>
            </div>
            {shown.action}
          </>
        ) : (
          <p className="text-muted-foreground">
            {fromGit && canDeploy ? "Choose a block to see that version or roll back to it." : "Choose a block to see that version."}
          </p>
        )}
      </div>
    </Card>
  )
}
