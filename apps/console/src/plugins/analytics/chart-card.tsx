"use client"

import dynamic from "next/dynamic"
import { useState } from "react"

import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { number } from "@/components/ui/totals"
import type { ReportPeriod, ReportPoint } from "@/contract/analytics"
import { formatDay } from "@/lib/format"

// Only these pages load the library that draws it.
const VisitorsChart = dynamic(() => import("./visitors-chart"), { ssr: false, loading: () => <Skeleton className="h-64 w-full" /> })

const WHAT = { visits: "Visits", pageviews: "Page views", requests: "Requests" } as const
type What = keyof typeof WHAT

/** "14 Dec", or "14:00" for the hours of the last day. */
export function pointName(date: string, period: ReportPeriod): string {
  if (period !== "24h") return formatDay(date)
  const at = new Date(date.includes("T") || date.endsWith("Z") ? date : `${date.replace(" ", "T")}Z`)
  return `${String(at.getUTCHours()).padStart(2, "0")}:00`
}

export function ChartCard({ days, before, period, periodName }: {
  days: ReportPoint[]; before: ReportPoint[] | null; period: ReportPeriod; periodName: string
}) {
  const [chosen, setChosen] = useState<What>("visits")
  const offered = (Object.keys(WHAT) as What[]).filter((key) => key !== "requests" || days.every((d) => d.requests !== null))
  const what = offered.includes(chosen) ? chosen : "visits"
  const each = period === "24h" ? "per hour" : "per day"
  const points = days.map((day, i) => ({
    name: pointName(day.date, period), now: day[what] ?? 0,
    before: before?.[i]?.[what] ?? null,
    // An hour is called the same a day earlier.
    beforeName: before?.[i] ? (period === "24h" ? "The day before" : pointName(before[i].date, period)) : null,
  }))
  return (
    <Card aria-labelledby="chart-name">
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="mr-auto">
          <h2 id="chart-name" className="font-semibold">{WHAT[what]} {each}</h2>
          {before && (
            <p className="flex items-center gap-4 text-[13px] text-muted-foreground">
              <Key name={`Last ${periodName}`} className="border-chart-1" />
              <Key name="Before that" className="border-dashed border-chart-axis" />
            </p>
          )}
        </div>
        <div role="group" aria-label="What the chart shows" className="flex gap-0.5 rounded-lg bg-muted p-[3px]">
          {offered.map((key) => (
            <button
              key={key} type="button" aria-pressed={key === what} onClick={() => setChosen(key)}
              className="cursor-pointer rounded-md px-3 py-1 text-[13px] font-medium text-muted-foreground transition-colors hover:text-foreground aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm"
            >
              {WHAT[key]}
            </button>
          ))}
        </div>
      </div>
      {points.every((p) => p.now === 0 && !p.before) ? (
        <p className="grid h-64 place-items-center text-muted-foreground">No {WHAT[what].toLowerCase()} in the last {periodName}.</p>
      ) : <VisitorsChart what={WHAT[what]} points={points} />}
      <table className="sr-only">
        <caption>{WHAT[what]} {each}, last {periodName}</caption>
        <thead><tr><th scope="col">{period === "24h" ? "Hour" : "Day"}</th><th scope="col">{WHAT[what]}</th>{before && <th scope="col">Before</th>}</tr></thead>
        <tbody>
          {points.map((p, i) => (
            <tr key={days[i].date}>
              <th scope="row">{p.name}</th><td>{number.format(p.now)}</td>{before && <td>{p.before === null ? "Unknown" : number.format(p.before)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  )
}

const Key = ({ name, className }: { name: string; className: string }) => (
  <span className="flex items-center gap-1.5"><span aria-hidden="true" className={`w-3.5 border-t-2 ${className}`} />{name}</span>
)
