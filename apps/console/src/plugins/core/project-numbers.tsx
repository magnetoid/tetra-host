"use client"

import Link from "next/link"
import { Fragment } from "react"

import type { ArrivedColumn, Numbers, Total } from "@/components/project/number-source"
import { Skeleton } from "@/components/ui/skeleton"
import { Sparkline } from "@/components/ui/sparkline"
import { size } from "@/components/usage/values"
import type { ProjectSummary } from "@/contract/projects"
import { cn } from "@/lib/cn"

const TILE = "relative flex min-h-[132px] min-w-0 flex-col rounded-2xl border border-border bg-card p-4"

/** All projects together. A plugin has two of them, and they arrive after the list. */
export function NumberTotals({ columns }: { columns: ArrivedColumn[] }) {
  return (
    <>
      <ul aria-label="All projects" className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {columns.map(({ segment, numbers }) => (
          <Fragment key={segment}>
            {numbers === undefined && <><TotalLoading /><TotalLoading /></>}
            {numbers?.totals.map((total) => <Tile key={total.name} total={total} />)}
          </Fragment>
        ))}
      </ul>
      {columns.map(({ segment, label, numbers }) => numbers === null && (
        <p key={segment} className="mt-3 text-[13px] text-muted-foreground">{`${label} couldn't be read now.`}</p>
      ))}
    </>
  )
}

const TotalLoading = () => (
  <li aria-hidden="true" className={TILE}><Skeleton className="w-16" /><Skeleton className="mt-3 h-6 w-24" /></li>
)

function Tile({ total: { name, value, line, label, bytes, href } }: { total: Total }) {
  return (
    <li className={cn(TILE, "hover:bg-sidebar")}>
      {/* The link covers the whole tile. */}
      <Link href={href} className="text-[13px] text-muted-foreground after:absolute after:inset-0">{name}</Link>
      <div className="mt-0.5 text-xl font-semibold tabular-nums tracking-[-0.015em] sm:text-2xl">{value ?? <Unknown />}</div>
      {value !== null && line.length > 0 && (
        <Sparkline label={label} values={line} say={bytes ? size : undefined} className="mt-auto h-11 w-full pt-3" />
      )}
    </li>
  )
}

const Unknown = () => (
  <span className="text-muted-foreground"><span aria-hidden="true">-</span><span className="sr-only">Unknown</span></span>
)

/** What a plugin counts for one project, where there is room for a column. */
export function NumberCell({ column: { label, numbers }, project }: { column: ArrivedColumn; project: string }) {
  const found = rowOf(numbers, project)
  return (
    <div className="hidden min-w-0 wide:block">
      {numbers === undefined ? <Skeleton className="w-14" /> : (
        <>
          <span className="sr-only">{label}: </span>
          {found ? <span className="tabular-nums">{found.value}</span> : <Unknown />}
          {found?.note && <div className="text-[13px] text-muted-foreground tabular-nums">{found.note}</div>}
          {found?.line && <Sparkline label={found.label ?? label} values={found.line} className="mt-1 block h-5 w-full max-w-32" />}
        </>
      )}
    </div>
  )
}

/** The same in one line, where there is no room for columns. */
export function NumberLine({ columns, project }: { columns: ArrivedColumn[]; project: string }) {
  return (
    <div className="text-[13px] text-muted-foreground tabular-nums wide:hidden">
      {columns.some((column) => column.numbers === undefined) ? <Skeleton className="w-40" /> : (
        columns.flatMap((column) => rowOf(column.numbers, project)?.phone ?? []).join(", ")
      )}
    </div>
  )
}

/** What only some projects have, such as attacks on them. Nothing until it is known. */
export function OnlyLines({ columns, project }: { columns: ArrivedColumn[]; project: string }) {
  return columns.map(({ segment, numbers }) => {
    const found = rowOf(numbers, project)
    return found && <div key={segment} className="text-[13px] text-status-warn tabular-nums">{found.phone}</div>
  })
}

/** Slugs are typed by people, and one may be called "constructor". */
const rowOf = (numbers: Numbers | null | undefined, project: string) =>
  numbers && Object.hasOwn(numbers.rows, project) ? numbers.rows[project] : undefined

/** The projects by a column, the most first and those it knows nothing of last. Without one as they come, by name. */
export function inOrder(projects: ProjectSummary[], by: ArrivedColumn | undefined): ProjectSummary[] {
  const most = (project: ProjectSummary) => rowOf(by?.numbers, project.slug)?.sort ?? -1
  return [...projects].sort((a, b) => most(b) - most(a))
}
