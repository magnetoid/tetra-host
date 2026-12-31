"use client"

import Link from "next/link"
import { Fragment, Suspense, use, type ReactNode } from "react"

import type { NumberColumn, Numbers, Total } from "@/components/project/number-source"
import { Skeleton } from "@/components/ui/skeleton"
import { Sparkline } from "@/components/ui/sparkline"
import { size } from "@/components/usage/values"
import type { ProjectSummary } from "@/contract/projects"
import { cn } from "@/lib/cn"

const TILE = "relative flex min-h-[132px] min-w-0 flex-col rounded-2xl border border-border bg-card p-4"

/** All projects together. A plugin has two of them, and they arrive after the list. */
export function NumberTotals({ columns }: { columns: NumberColumn[] }) {
  return (
    <>
      <ul aria-label="All projects" className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {columns.map((column) => (
          <Suspense key={column.segment} fallback={<><TotalLoading /><TotalLoading /></>}>
            <Totals numbers={column.numbers} />
          </Suspense>
        ))}
      </ul>
      {columns.map((column) => (
        <Suspense key={column.segment} fallback={null}><NotRead column={column} /></Suspense>
      ))}
    </>
  )
}

const TotalLoading = () => (
  <li aria-hidden="true" className={TILE}><Skeleton className="w-16" /><Skeleton className="mt-3 h-6 w-24" /></li>
)

function Totals({ numbers }: Pick<NumberColumn, "numbers">) {
  return use(numbers)?.totals.map((total) => <Tile key={total.name} total={total} />)
}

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

function NotRead({ column: { label, numbers } }: { column: NumberColumn }) {
  return use(numbers) === null && <p className="mt-3 text-[13px] text-muted-foreground">{`${label} couldn't be read now.`}</p>
}

const Unknown = () => (
  <span className="text-muted-foreground"><span aria-hidden="true">-</span><span className="sr-only">Unknown</span></span>
)

/** What a plugin counts for one project, where there is room for a column. */
export function NumberCell({ column, project }: { column: NumberColumn; project: string }) {
  return (
    <div className="hidden min-w-0 wide:block">
      <Suspense fallback={<Skeleton className="w-14" />}><Cell numbers={column.numbers} label={column.label} project={project} /></Suspense>
    </div>
  )
}

function Cell({ numbers, label, project }: Pick<NumberColumn, "numbers" | "label"> & { project: string }) {
  const found = rowOf(use(numbers), project)
  return (
    <>
      <span className="sr-only">{label}: </span>
      {found ? <span className="tabular-nums">{found.value}</span> : <Unknown />}
      {found?.note && <div className="text-[13px] text-muted-foreground tabular-nums">{found.note}</div>}
      {found?.line && <Sparkline label={found.label ?? label} values={found.line} className="mt-1 block h-5 w-full max-w-32" />}
    </>
  )
}

/** The same in one line, where there is no room for columns. */
export function NumberLine({ columns, project }: { columns: NumberColumn[]; project: string }) {
  return (
    <div className="text-[13px] text-muted-foreground tabular-nums wide:hidden">
      <Suspense fallback={<Skeleton className="w-40" />}><Line columns={columns} project={project} /></Suspense>
    </div>
  )
}

function Line({ columns, project }: { columns: NumberColumn[]; project: string }) {
  return columns.flatMap((column) => rowOf(use(column.numbers), project)?.phone ?? []).map((words, i) => (
    <Fragment key={words}>{i > 0 && ", "}{words}</Fragment>
  ))
}

/** Slugs are typed by people, and one may be called "constructor". */
const rowOf = (numbers: Numbers | null, project: string) =>
  numbers && Object.hasOwn(numbers.rows, project) ? numbers.rows[project] : undefined

/** The projects by a column, the most first and those it knows nothing of last. Without one as they come, by name. */
export function InOrder({ by, projects, children }: {
  by: NumberColumn | undefined
  projects: ProjectSummary[]
  children: (projects: ProjectSummary[]) => ReactNode
}) {
  return (
    <Suspense fallback={children(projects)}><Sorted by={by} projects={projects}>{children}</Sorted></Suspense>
  )
}

function Sorted({ by, projects, children }: Parameters<typeof InOrder>[0]) {
  if (!by) return children(projects)
  const numbers = use(by.numbers)
  const most = (project: ProjectSummary) => rowOf(numbers, project.slug)?.sort ?? -1
  return children([...projects].sort((a, b) => most(b) - most(a)))
}
