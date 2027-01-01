import { TrendingDown, TrendingUp } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { number, Totals } from "@/components/ui/totals"
import type { AnalyticsReport } from "@/contract/analytics"
import { formatSeconds, formatSize } from "@/lib/format"

const TYPICAL = { "100": "Under 0.1 s", "300": "Under 0.3 s", "1000": "Under 1 s", "3000": "Under 3 s", more: "Over 3 s" }

/** "21%" of all, and "0.4%" when it is few. */
export function part(some: number, all: number): string {
  if (some === 0 || all === 0) return "0%"
  const share = (some / all) * 100
  return share < 0.1 ? "Under 0.1%" : `${share < 1 ? share.toFixed(1) : Math.round(share)}%`
}

/** The numbers that matter most, each with how it changed. What isn't known of some visitors only is left out. */
export function StatCards({ report, periodName }: { report: AnalyticsReport; periodName: string }) {
  const { totals, change } = report
  const served = totals.requests !== null
  return (
    <>
      <ul aria-label="Totals" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <Stat name="Visitors" value={number.format(totals.visitors)} change={change.visitors} periodName={periodName} />
        <Stat name="Page views" value={number.format(totals.pageviews)} change={change.pageviews} periodName={periodName} />
        {served ? (
          <>
            <Stat name="Requests" value={number.format(totals.requests!)} change={change.requests} periodName={periodName} />
            <Stat name="Failed" value={number.format(totals.failed ?? 0)} change={change.failed} periodName={periodName} moreIs="worse" />
            <Stat name="Typical answer" value={totals.typical ? TYPICAL[totals.typical] : "Unknown"} />
          </>
        ) : <Stat name="Visits" value={number.format(totals.visits)} change={change.visits} periodName={periodName} />}
      </ul>
      <Totals label="More numbers" values={[
        ["Left after one page", `${totals.bounceRate}%`],
        ["Average visit", totals.visits ? formatSeconds(totals.averageSeconds) : "None yet"],
        ...(served ? [
          ["From robots", part(totals.robots ?? 0, totals.requests!)],
          ["Sent", totals.bytes ? formatSize(totals.bytes) : "Nothing"],
        ] as [string, string][] : []),
      ]} />
    </>
  )
}

function Stat({ name, value, change = null, periodName, moreIs = "better" }: {
  name: string; value: string; change?: number | null; periodName?: string; moreIs?: "better" | "worse"
}) {
  const up = (change ?? 0) > 0
  const Arrow = up ? TrendingUp : TrendingDown
  return (
    <li className="min-w-0 last:max-sm:odd:col-span-2">
      <Card className="flex h-full flex-col gap-1 p-4">
        <div className="text-[13px] text-muted-foreground">{name}</div>
        <div className="truncate text-2xl font-semibold tracking-[-0.015em] tabular-nums">{value}</div>
        {change !== null && (
          <Badge tone={change === 0 ? "off" : up === (moreIs === "better") ? "ok" : "warn"} className="mt-1 tabular-nums">
            {change !== 0 && <Arrow aria-hidden="true" className="size-3" />}
            <span aria-hidden="true">{change > 0 ? "+" : ""}{change}%</span>
            <span className="sr-only">
              {change === 0 ? "As many as" : `${Math.abs(change)}% ${up ? "more" : "fewer"} than`} in the {periodName} before
            </span>
          </Badge>
        )}
      </Card>
    </li>
  )
}
