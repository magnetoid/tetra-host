import Link from "next/link"

import { MakeLiveButton } from "@/components/project/make-live-button"
import { StatusDot } from "@/components/project/status-dot"
import { StaysCurrent } from "@/components/project/use-refresh-while"
import type { AppDetail, Deployment } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { isRunning, versionName } from "@/lib/format"
import { appLink } from "@/lib/project-link"
import { requestTime } from "@/lib/request-time"

import type { AppScreenProps } from "../registry"
import { AppParts } from "./app-parts"
import { LiveVersion } from "./live-version"
import { VersionHistory } from "./version-history"

/** What is live of one app, its last 30 days, what it is made of and what plugins say about it. */
export async function AppOverviewScreen({ project, app, service, cards, useCards }: AppScreenProps) {
  const { slug, environment } = project
  const env = environment.slug
  const path = `/console/projects/${encodeURIComponent(slug)}`
  const [detail, deployments] = await Promise.all([
    api<AppDetail>(`${path}/apps/${encodeURIComponent(app)}?${new URLSearchParams({ env })}`),
    api<Deployment[]>(`${path}/deployments?${new URLSearchParams({ env, app })}`),
  ])
  const fromGit = service.origin === "git"
  const preview = environment.kind === "preview"
  const coming = deployments.find(isRunning)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <StaysCurrent busy={coming !== undefined || service.busy !== null} />
      {preview && (
        <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-lg bg-status-live-soft px-3.5 py-2.5">
          <p className="min-w-0 flex-[1_1_200px] wrap-anywhere">
            You're looking at the {environment.name} branch. Visitors don't see this version.
          </p>
          {/* Making a preview live is always about its main app. */}
          {detail.live && fromGit && app === project.mainApp && <MakeLiveButton project={slug} env={env} />}
        </div>
      )}
      {coming && (
        <p className="flex items-center gap-2">
          <StatusDot tone="live" busy />
          <span className="min-w-0 truncate">
            Deploying now:{" "}
            <Link href={appLink(slug, app, "deployments", { env, id: coming.id })} className="text-link underline">
              {versionName(coming)}
            </Link>
          </span>
        </p>
      )}
      {!preview && detail.waiting && (
        <p className="rounded-lg bg-status-live-soft px-3.5 py-2.5">
          Its variables were changed. The app gets them with its next deployment, not with a restart.{" "}
          <Link href={appLink(slug, app, "variables", { env })} className="text-link underline">See the variables</Link>
        </p>
      )}
      <LiveVersion project={slug} environment={environment} service={service} live={detail.live} last={fromGit ? deployments[0] : undefined} />
      {!preview && deployments.length > 0 && (
        <VersionHistory
          project={slug} env={env} app={app} deployments={deployments} fromGit={fromGit} now={requestTime().toISOString()}
        />
      )}
      <AppParts parts={detail.parts} partsNote={detail.partsNote} />
      {useCards}
      {!preview && cards}
    </div>
  )
}
