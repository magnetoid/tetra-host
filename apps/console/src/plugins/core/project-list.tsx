"use client"

import { FolderKanban } from "lucide-react"
import Link from "next/link"
import { useState } from "react"

import { StatusDot } from "@/components/project/status-dot"
import { useStaysCurrent } from "@/components/project/use-refresh-while"
import { BandDates, VersionBand } from "@/components/project/version-band"
import { NewMenu } from "@/components/shell/new-menu"
import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import type { ImportSummary } from "@/contract/imports"
import type { Item } from "@/contract/plugins"
import type { ProjectSummary } from "@/contract/projects"
import { bandStart } from "@/lib/band"
import { formatDay, isRunning, versionName } from "@/lib/format"

import { ImportedProject } from "./imported-project"

const COLUMNS =
  "wide:grid-cols-[minmax(170px,1.1fr)_minmax(160px,1.5fr)_minmax(150px,1.2fr)] wide:gap-7"

export function ProjectList({ projects, imports = [], importsUnavailable = false, newItems, now }: { projects: ProjectSummary[]; imports?: ImportSummary[]; importsUnavailable?: boolean; newItems: Item[]; now: string }) {
  const [query, setQuery] = useState("")
  useStaysCurrent(projects.some((p) => p.deployments.some(isRunning)))
  const wanted = query.trim().toLowerCase()
  const shown = projects.filter((p) => `${p.name}\n${p.address ?? ""}`.toLowerCase().includes(wanted))
  const shownImports = imports.filter((run) => `${run.project}\n${run.id}`.toLowerCase().includes(wanted))
  const hasProjects = projects.length > 0 || imports.length > 0
  const today = new Date(now)
  return (
    <>
      <PageHeader title="Projects">
        {hasProjects && (
          <Input
            type="search"
            aria-label="Find a project"
            placeholder="Find a project"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            className="w-44"
          />
        )}
        <NewMenu items={newItems} />
      </PageHeader>
      {importsUnavailable && <p role="status" className="px-2 pb-4 text-muted-foreground">Import runs could not be loaded.</p>}
      {!hasProjects ? (!importsUnavailable && (
        <Empty
          icon={FolderKanban} title="No projects yet"
          action={<Button asChild><Link href="/new/project">Add your first project</Link></Button>}
        >
          A project holds one site or app and everything it needs.
        </Empty>
      )) : (
        <>
          <div className={`hidden px-2 pb-2 text-[13px] text-muted-foreground wide:grid ${COLUMNS}`} aria-hidden="true">
            <div>Project</div>
            <BandDates from={bandStart(today)} />
            <div>Last change</div>
          </div>
          <ul className="rows-arrive border-t border-border">
            {shown.map((project) => (
              <Row key={project.slug} project={project} now={today} />
            ))}
            {shownImports.map((run) => <ImportedProject key={run.id} run={run} columns={COLUMNS} />)}
          </ul>
          {shown.length === 0 && shownImports.length === 0 ? (
            <p className="px-2 py-6 text-muted-foreground">No project matches that name.</p>
          ) : shown.length > 0 && (
            <p className="px-2 py-3.5 text-[13px] text-muted-foreground">
              Each band is one version and how long it was live. Blue is live now, red is a deployment that failed.
            </p>
          )}
        </>
      )}
    </>
  )
}

function Row({ project, now }: { project: ProjectSummary; now: Date }) {
  const change = lastChange(project)
  return (
    <li
      className={`relative grid grid-cols-[minmax(0,1fr)] items-center gap-2.5 border-b border-border px-2 py-[18px] hover:bg-sidebar ${COLUMNS}`}
    >
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <StatusDot tone={project.state === "live" ? "ok" : "off"} busy={project.deployments.some(isRunning)} />
          {/* The link covers the whole row. */}
          <Link href={`/projects/${project.slug}`} className="truncate text-[15px] font-semibold after:absolute after:inset-0">
            {project.name}
          </Link>
        </div>
        {project.address && <div className="truncate pl-4 text-[13px] text-muted-foreground">{project.address}</div>}
      </div>
      <VersionBand deployments={project.deployments} now={now} size="small" />
      <div className="min-w-0">
        {change.name && <div className="truncate">{change.name}</div>}
        <div className={`text-[13px] ${change.failed ? "text-status-err" : "text-muted-foreground"}`}>{change.text}</div>
      </div>
    </li>
  )
}

function lastChange({ state, deployments }: ProjectSummary): { name?: string; text: string; failed?: boolean } {
  const latest = deployments.find((d) => d.status !== "cancelled")
  if (!latest) return { text: "Nothing deployed yet" }
  const name = versionName(latest)
  if (latest.status === "error") {
    const day = formatDay(latest.createdAt)
    if (state !== "live") return { name, failed: true, text: `Failed ${day}` }
    return { name, failed: true, text: `Failed ${day}, ${latest.liveAt ? "still live" : "old version still live"}` }
  }
  if (!latest.liveAt) return { name, text: "Deploying now" }
  const day = formatDay(latest.liveAt)
  return { name, text: { live: `Live since ${day}`, unknown: `Deployed ${day}`, stopped: "Stopped", empty: "Stopped" }[state] }
}
