"use client"

import { FolderKanban, Mail } from "lucide-react"
import Link from "next/link"
import { usePathname, useSearchParams } from "next/navigation"
import { Fragment, useState, type CSSProperties } from "react"

import type { ArrivedColumn, NumberColumn } from "@/components/project/number-source"
import { mainAppOf, problemOf, toneOf, wordsOf } from "@/components/project/service-state"
import { StatusDot } from "@/components/project/status-dot"
import { useNumbers } from "@/components/project/use-numbers"
import { useStaysCurrent } from "@/components/project/use-refresh-while"
import { BandDates, VersionBand } from "@/components/project/version-band"
import { NewMenu } from "@/components/shell/new-menu"
import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { PeriodNav } from "@/components/ui/period-nav"
import { Select } from "@/components/ui/select"
import type { AnalyticsPeriod } from "@/contract/analytics"
import type { Item } from "@/contract/plugins"
import type { ProjectSummary } from "@/contract/projects"
import { USAGE_PERIODS } from "@/contract/usage"
import { bandStart } from "@/lib/band"
import { isRunning, versionName } from "@/lib/format"

import { inOrder, NumberCell, NumberLine, NumberTotals } from "./project-numbers"

const COLUMNS = "wide:grid-cols-(--columns) wide:gap-4 lg:gap-6"
/** Beside the open menu a window of 821 pixels leaves 529 for a row. */
const widths = (numbers: number) => ({
  "--columns": `minmax(120px,1.1fr) minmax(80px,1.5fr) ${"minmax(72px,.7fr) ".repeat(numbers)}minmax(110px,1.2fr)`,
}) as CSSProperties

export function ProjectList({ projects, newItems, now, columns: asked, period, askOwnerOf }: {
  projects: ProjectSummary[]
  newItems: Item[]
  now: string
  /** What plugins count for each project. */
  columns: NumberColumn[]
  period: AnalyticsPeriod
  /** The account's name, for somebody who has only the projects that they were given. */
  askOwnerOf?: string
}) {
  const [query, setQuery] = useState("")
  const path = usePathname()
  const search = useSearchParams()
  const columns = useNumbers(asked, period)
  const by = columns.find((column) => column.segment === search.get("sort"))
  useStaysCurrent(projects.some((p) => p.busy || p.deployments.some(isRunning)))
  const wanted = query.trim().toLowerCase()
  const shown = projects.filter((p) => `${p.name}\n${p.address ?? ""}`.toLowerCase().includes(wanted))
  const today = new Date(now)

  /** The server isn't asked: everything to sort by is here. */
  function sortBy(segment: string) {
    const address = new URLSearchParams(search)
    if (segment === "name") address.delete("sort")
    else address.set("sort", segment)
    window.history.replaceState(null, "", address.size > 0 ? `${path}?${address}` : path)
  }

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
      {projects.length === 0 && askOwnerOf ? (
        <Empty icon={FolderKanban} title="You don't have any projects here yet">Ask an owner of {askOwnerOf}.</Empty>
      ) : projects.length === 0 ? (
        <Empty
          icon={FolderKanban} title="No projects yet"
          action={<Button asChild><Link href="/new/project">Add your first project</Link></Button>}
        >
          A project holds one site or app and everything it needs.
        </Empty>
      ) : (
        <div style={widths(columns.length)}>
          {columns.length > 0 && (
            <div className="mb-8">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                <PeriodNav href={by ? `${path}?sort=${by.segment}` : path} period={period} periods={USAGE_PERIODS} />
                <Field label="Sort by" className="flex items-center gap-2 text-[13px] text-muted-foreground *:font-normal">
                  <Select value={by?.segment ?? "name"} className="text-foreground" onChange={(event) => sortBy(event.target.value)}>
                    <option value="name">Name</option>
                    {columns.map((column) => <option key={column.segment} value={column.segment}>{column.label}</option>)}
                  </Select>
                </Field>
              </div>
              <NumberTotals columns={columns} />
            </div>
          )}
          <div className={`hidden px-2 pb-2 text-[13px] text-muted-foreground wide:grid ${COLUMNS}`} aria-hidden="true">
            <div>Project</div>
            <BandDates from={bandStart(today)} />
            {columns.map((column) => <div key={column.segment}>{column.label}</div>)}
            <div>Last change</div>
          </div>
          <ul className="rows-arrive border-t border-border">
            {inOrder(shown, by).map((project) => project.access === "mail" ? <MailRow key={project.slug} project={project} /> : <Row key={project.slug} project={project} now={today} columns={columns} />)}
          </ul>
          {shown.length === 0 ? (
            <p className="px-2 py-6 text-muted-foreground">No project matches that name.</p>
          ) : (
            <p className="px-2 py-3.5 text-[13px] text-muted-foreground">
              Each band is one version and how long it was live. Blue is live now, red is a deployment that failed.
            </p>
          )}
        </div>
      )}
    </>
  )
}

/** Somebody who was given only its mail isn't told about its apps. */
function MailRow({ project }: { project: ProjectSummary }) {
  return (
    <li className={`relative grid grid-cols-[minmax(0,1fr)] items-center gap-2.5 border-b border-border px-2 py-[18px] hover:bg-sidebar ${COLUMNS}`}>
      <div className="flex min-w-0 items-center gap-2">
        <Mail aria-hidden="true" className="-ml-0.5 size-3 shrink-0 text-muted-foreground" />
        <Link href={`/projects/${project.slug}`} className="truncate text-[15px] font-semibold after:absolute after:inset-0">{project.name}</Link>
      </div>
      <p className="text-muted-foreground wide:col-span-2">You look after its mail</p>
    </li>
  )
}

function Row({ project, now, columns }: { project: ProjectSummary; now: Date; columns: ArrivedColumn[] }) {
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
      {columns.map((column) => <NumberCell key={column.segment} column={column} project={project.slug} />)}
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
        {columns.length > 0 && <NumberLine columns={columns} project={project.slug} />}
      </div>
    </li>
  )
}
