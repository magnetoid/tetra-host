import Link from "next/link"

import { MakeLiveButton } from "@/components/project/make-live-button"
import { StatusDot } from "@/components/project/status-dot"
import { Alert } from "@/components/ui/alert"
import { StaysCurrent } from "@/components/project/use-refresh-while"
import type { AppDetail, Deployment } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"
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
  const [detail, deployments, capabilities] = await Promise.all([
    api<AppDetail>(`${path}/apps/${encodeURIComponent(app)}?${new URLSearchParams({ env })}`),
    api<Deployment[]>(`${path}/deployments?${new URLSearchParams({ env, app })}`),
    getCapabilities(),
  ])
  const canDeploy = !isLimited(capabilities)
  const fromGit = service.origin === "git"
  const preview = environment.kind === "preview"
  const coming = deployments.find(isRunning)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <StaysCurrent busy={coming !== undefined || service.busy !== null} />
      {preview && (
        <Alert
          tone="info"
          // Making a preview live is always about its main app.
          action={canDeploy && detail.live && fromGit && app === project.mainApp && <MakeLiveButton project={slug} env={env} />}
        >
          You're looking at the {environment.name} branch. Visitors don't see this version.
        </Alert>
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
        <Alert tone="info">
          Its variables were changed. The app gets them with its next deployment, not with a restart.{" "}
          <Link href={appLink(slug, app, "variables", { env })} className="text-link underline">See the variables</Link>
        </Alert>
      )}
      <LiveVersion project={slug} environment={environment} service={service} live={detail.live} last={fromGit ? deployments[0] : undefined} />
      {!preview && deployments.length > 0 && (
        <VersionHistory
          project={slug} env={env} app={app} deployments={deployments} fromGit={fromGit} canDeploy={canDeploy} now={requestTime().toISOString()}
        />
      )}
      <AppParts parts={detail.parts} partsNote={detail.partsNote} />
      {useCards}
      {!preview && cards}
    </div>
  )
}
