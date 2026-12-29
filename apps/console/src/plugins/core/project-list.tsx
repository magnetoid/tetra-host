"use client"

import { FolderKanban } from "lucide-react"
import Link from "next/link"
import { Fragment, useState } from "react"

import { mainAppOf, problemOf, toneOf, wordsOf } from "@/components/project/service-state"
import { StatusDot } from "@/components/project/status-dot"
import { useStaysCurrent } from "@/components/project/use-refresh-while"
import { BandDates, VersionBand } from "@/components/project/version-band"
import { NewMenu } from "@/components/shell/new-menu"
import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import type { Item } from "@/contract/plugins"
import type { ProjectSummary } from "@/contract/projects"
import { bandStart } from "@/lib/band"
import { isRunning, versionName } from "@/lib/format"

const COLUMNS =
  "wide:grid-cols-[minmax(170px,1.1fr)_minmax(160px,1.5fr)_minmax(150px,1.2fr)] wide:gap-7"

export function ProjectList({ projects, newItems, now }: { projects: ProjectSummary[]; newItems: Item[]; now: string }) {
  const [query, setQuery] = useState("")
  useStaysCurrent(projects.some((p) => p.busy || p.deployments.some(isRunning)))
  const wanted = query.trim().toLowerCase()
  const shown = projects.filter((p) => `${p.name}\n${p.address ?? ""}`.toLowerCase().includes(wanted))
  const today = new Date(now)
  return (
    <>
      <PageHeader title="Projects">
        {projects.length > 0 && (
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
      {projects.length === 0 ? (
        <Empty
          icon={FolderKanban} title="No projects yet"
          action={<Button asChild><Link href="/new/project">Add your first project</Link></Button>}
        >
          A project holds one site or app and everything it needs.
        </Empty>
      ) : (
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
          </ul>
          {shown.length === 0 ? (
            <p className="px-2 py-6 text-muted-foreground">No project matches that name.</p>
          ) : (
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
  const main = mainAppOf(project)
  const latest = project.deployments.find((d) => d.status !== "cancelled")
  const empty = !latest && project.state === "empty"
  return (
    <li
      className={`relative grid grid-cols-[minmax(0,1fr)] items-center gap-2.5 border-b border-border px-2 py-[18px] hover:bg-sidebar ${COLUMNS}`}
    >
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <StatusDot tone={toneOf(main)} busy={main.busy !== null} />
          {/* The link covers the whole row. */}
          <Link href={`/projects/${project.slug}`} className="truncate text-[15px] font-semibold after:absolute after:inset-0">
            {project.name}
          </Link>
        </div>
        {project.address && <div className="truncate pl-4 text-[13px] text-muted-foreground">{project.address}</div>}
      </div>
      <VersionBand deployments={project.deployments} now={now} size="small" />
      <div className="min-w-0">
        {latest && <div className="truncate">{versionName(latest)}</div>}
        <div className="text-[13px] wrap-anywhere text-muted-foreground">
          {empty ? "Nothing deployed yet" : wordsOf(main).map(({ text, problem }, i) => (
            <Fragment key={text}>{i > 0 && ". "}<span className={problem && "text-status-err"}>{text}</span></Fragment>
          ))}
        </div>
        {project.problems.filter((p) => !p.main).map((p) => (
          <div key={`${p.ref} ${p.what}`} className="text-[13px] wrap-anywhere text-status-err">{problemOf(p)}</div>
        ))}
      </div>
    </li>
  )
}
