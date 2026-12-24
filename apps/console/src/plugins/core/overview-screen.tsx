import Link from "next/link"
import type { ReactNode } from "react"

import { AddApp } from "@/components/project/add-app"
import { MakeLiveButton } from "@/components/project/make-live-button"
import { OriginNote } from "@/components/project/origin-note"
import { ServiceGroup, ServiceRows } from "@/components/project/service-group"
import { ServiceMenu } from "@/components/project/service-menu"
import { StatusDot } from "@/components/project/status-dot"
import { KeepRefreshing } from "@/components/project/use-refresh-while"
import { NewMenu } from "@/components/shell/new-menu"
import { Card } from "@/components/ui/card"
import { segmentOf, type Capabilities, type Item } from "@/contract/plugins"
import type { Deployment, ProjectDetail, Service } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { formatDay, formatSeconds, isRunning, shortCommit, versionName } from "@/lib/format"
import { projectLink } from "@/lib/project-link"
import { requestTime } from "@/lib/request-time"

import type { ProjectScreenProps } from "../registry"
import { KeptDataGroup } from "./kept-data"
import { VersionHistory } from "./version-history"

/** All the project's services, then what is live of its main app, its last 30 days and what plugins say about it. */
export async function OverviewScreen({ project, cards, pluginServices }: ProjectScreenProps) {
  const { slug, environment, services, mainApp } = project
  const capabilities = await getCapabilities()
  const { new_items: newItems, service_pages: pages } = capabilities.items
  const can = canChange(capabilities)
  // Mail, DNS and storage belong to the project, not to one of its environments.
  const others = environment.kind === "production" ? pluginServices : null
  if (!mainApp) {
    return (
      <div className="grid gap-5">
        <AddApp project={project} newItems={newItems} />
        {(services.length > 0 || project.keptData.length > 0 || others) && <Services project={project} pages={pages} can={can} others={others} />}
      </div>
    )
  }
  const service = services.find((s) => s.kind === "app" && s.name === mainApp)
  const origin = service?.origin ?? null
  const preview = environment.kind === "preview"
  const deployments = await api<Deployment[]>(
    `/console/projects/${encodeURIComponent(slug)}/deployments?${new URLSearchParams({ env: environment.slug, app: mainApp })}`,
  )
  const coming = deployments.find(isRunning)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      {preview && (
        <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-lg bg-status-live-soft px-3.5 py-2.5">
          <p className="min-w-0 flex-[1_1_200px] wrap-anywhere">
            You're looking at the {environment.name} branch. Visitors don't see this version.
          </p>
          {project.live && origin === "git" && <MakeLiveButton project={slug} env={environment.slug} mainApp={mainApp} />}
        </div>
      )}
      {coming && (
        <p className="flex items-center gap-2">
          <KeepRefreshing />
          <StatusDot tone="live" busy />
          <span className="min-w-0 truncate">
            Deploying now:{" "}
            <Link
              href={projectLink(slug, "deployments", { env: environment.slug, app: mainApp, mainApp, id: coming.id })}
              className="text-link hover:underline"
            >
              {versionName(coming)}
            </Link>
          </span>
        </p>
      )}
      <Services project={project} newItems={newItems} pages={pages} can={can} others={others} />
      <Live project={project} origin={origin} state={service?.state ?? "unknown"} />
      {!preview && deployments.length > 0 && (
        <VersionHistory
          project={slug}
          env={environment.slug}
          app={mainApp}
          mainApp={mainApp}
          deployments={deployments}
          fromGit={origin === "git"}
          now={requestTime().toISOString()}
        />
      )}
      {environment.kind === "production" && cards}
    </div>
  )
}

function Live({ project, origin, state }: { project: ProjectDetail; origin: Service["origin"]; state: Service["state"] }) {
  const { slug, environment, mainApp, live, address } = project
  const kind = environment.kind
  // With more apps, whose version this is has to be said.
  const whose = project.services.filter((s) => s.kind === "app").length > 1 ? `${mainApp}: ` : ""
  if (!live) {
    return (
      <Card>
        <h2 className="text-base font-semibold">{whose}Nothing is live yet</h2>
        <p className="mt-1 text-muted-foreground">Deploy the app to put its first version online.</p>
      </Card>
    )
  }
  const day = formatDay(live.liveAt ?? live.createdAt)
  return (
    <Card>
      <h2 className="mb-3.5 flex items-center gap-2 text-base font-semibold">
        <StatusDot tone={state === "running" ? "ok" : "off"} />
        {whose}
        {state === "stopped"
          ? "Stopped"
          : state === "unknown"
            ? "The server can't say if this is running"
            : kind === "production" ? "Live" : `${kind === "preview" ? "Preview" : environment.name} is ready`}
      </h2>
      <dl className="grid grid-cols-[88px_minmax(0,1fr)] gap-x-4 gap-y-2 wide:grid-cols-[110px_minmax(0,1fr)]">
        {address && (
          <Fact name="Address">
            <a href={`https://${address}`} target="_blank" rel="noreferrer" className="text-link hover:underline">
              {address}
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          </Fact>
        )}
        <Fact name="Version">{versionName(live)}</Fact>
        {live.commit && (
          <Fact name="From">
            {live.branch} branch, commit {shortCommit(live.commit)}
          </Fact>
        )}
        <Fact name="Deployed">
          {`${day}${live.author ? ` by ${live.author}` : ""}${live.seconds === null ? "" : `, in ${formatSeconds(live.seconds)}`}`}
        </Fact>
      </dl>
      <div className="mt-4">
        {origin === "git" ? (
          <Link
            href={projectLink(slug, "deployments", { env: environment.slug, app: mainApp, mainApp, id: live.id })}
            className="text-link hover:underline"
          >
            See the build log
          </Link>
        ) : (
          <OriginNote origin={origin} />
        )}
      </div>
    </Card>
  )
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </>
  )
}

const STATES: Record<Service["state"], string> = { running: "Running", stopped: "Stopped", unknown: "Unknown" }

/** A service whose kind has a page, from a plugin that is on, leads to it, and any other app to its deployments. */
function pageOf(project: ProjectDetail, service: Service, pages: Item[]): string | null {
  const page = pages.find((item) => item.kind === service.kind)
  const env = project.environment.slug
  if (page) return projectLink(project.slug, `${segmentOf(page)}/${encodeURIComponent(service.ref)}`, { env })
  return service.kind === "app" ? projectLink(project.slug, "deployments", { env, app: service.name, mainApp: project.mainApp }) : null
}

type Can = { change: boolean; databases: boolean }

/** Owners and admins change services. A database's actions are the Databases plugin's, so they go with it. */
function canChange({ person, plugins }: Capabilities): Can {
  return { change: person.role !== "member", databases: plugins.includes("databases") }
}

/** The menu of one service, or nothing when it has no action. Previews follow their branch, so they have none. */
function menuOf(project: ProjectDetail, service: Service, can: Can) {
  if (!can.change || project.environment.kind === "preview") return null
  if (service.kind === "database" && !can.databases) return null
  const kept = service.origin === "template" || service.origin === "imported"
  const actions =
    service.kind === "database" ? `/databases/${encodeURIComponent(service.ref)}`
    : kept ? `/apps/${encodeURIComponent(service.ref)}`
    : null
  return (
    <ServiceMenu
      project={project.slug} env={project.environment.slug} id={service.id} name={service.name} kind={service.kind}
      actions={actions} removable dataBox={kept}
    />
  )
}

function Services({
  project, newItems, pages, can, others,
}: { project: ProjectDetail; newItems?: Item[]; pages: Item[]; can: Can; others: ReactNode }) {
  const { slug, environment } = project
  const rows = (kind: Service["kind"]) => project.services.filter((s) => s.kind === kind).map((s) => ({
    id: s.id,
    name: s.name,
    href: pageOf(project, s, pages),
    detail: s.address ? (
      <>
        {s.detail}
        {" · "}
        <a href={`https://${s.address}`} target="_blank" rel="noreferrer" className="text-link hover:underline">
          {s.address}
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
      </>
    ) : s.detail,
    state: { good: s.state === "running", label: STATES[s.state] },
    menu: menuOf(project, s, can),
  }))
  const [apps, databases] = [rows("app"), rows("database")]
  return (
    <Card aria-labelledby="services">
      <div className="mb-3.5 flex items-center gap-3">
        <h2 id="services" className="mr-auto text-base font-semibold">Services</h2>
        {newItems && (
          <NewMenu
            items={newItems}
            project={slug}
            env={environment.kind === "production" ? undefined : environment.slug}
            variant="secondary"
          />
        )}
      </div>
      <div className="-mb-2">
        {apps.length > 0 && <ServiceGroup title="Apps"><ServiceRows rows={apps} /></ServiceGroup>}
        {databases.length > 0 && <ServiceGroup title="Databases"><ServiceRows rows={databases} /></ServiceGroup>}
        {others}
        {project.keptData.length > 0 && <KeptDataGroup project={slug} kept={project.keptData} canDelete={can.change} />}
      </div>
    </Card>
  )
}
