import { X } from "lucide-react"
import Link from "next/link"
import type { ComponentProps } from "react"

import { Badge } from "@/components/ui/badge"
import { PeriodNav } from "@/components/ui/period-nav"
import { PERIODS, REPORT_PERIODS, reportPeriodOf, type AnalyticsReport, type Narrow } from "@/contract/analytics"

import { ChartCard } from "./chart-card"
import { nameOf, Parts } from "./parts"
import { isNarrowed, onlyOf, reportAddress, type Chosen } from "./report-address"
import { SaveCsv } from "./save-csv"
import { StatCards } from "./stat-cards"

const NARROWED: Record<Narrow, string> = { page: "Page", source: "From", country: "Country", device: "Device" }

/** What the address asks for. Some visitors only are known for 90 days at most. */
export function chosenFrom(search: Record<string, string | undefined>): Chosen {
  const only = onlyOf(search)
  const period = reportPeriodOf(search.period)
  return { only, period: period === "12m" && Object.keys(only).length > 0 ? "90d" : period, show: search.show }
}

/** What the backend is asked, besides whose report it is. */
export const askedOf = ({ period, only }: Chosen) => new URLSearchParams({ period, ...only })

/** Who is there now, the period and the file. */
export function ReportTools({ report, href, chosen, canSave = true }: { report: AnalyticsReport; href: string; chosen: Chosen; canSave?: boolean }) {
  const narrowed = isNarrowed(chosen)
  const csv = new URLSearchParams({ ...Object.fromEntries(askedOf(chosen)), ...(report.app && { app: report.app }) })
  return (
    <>
      {report.counted && (
        <Badge tone={report.online ? "ok" : "off"}>
          <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />{report.online} online now
        </Badge>
      )}
      <PeriodNav
        // The period is added by the menu itself.
        href={reportAddress(href, { ...chosen, period: "7d" })} period={chosen.period} periods={narrowed ? PERIODS : REPORT_PERIODS}
      />
      {report.counted && canSave && <SaveCsv address={`/api/analytics-export?${csv}`} />}
    </>
  )
}

/** Everything Analytics shows of the whole team, or of one app. */
export function ReportView({ report, href, chosen, first }: {
  report: AnalyticsReport; href: string; chosen: Chosen; first?: ComponentProps<typeof Parts>["first"]
}) {
  const without = (name: Narrow) => ({ ...chosen, only: Object.fromEntries(Object.entries(chosen.only).filter(([key]) => key !== name)) })
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      {isNarrowed(chosen) && (
        <ul aria-label="Only these visitors" className="flex flex-wrap items-center gap-2">
          {(Object.entries(chosen.only) as [Narrow, string][]).map(([name, value]) => (
            <li key={name} className="min-w-0">
              <Badge className="max-w-full py-1 text-foreground">
                <span className="truncate">{NARROWED[name]}: {nameOf(name, value)}</span>
                <Link href={reportAddress(href, without(name))} scroll={false} aria-label={`Show all again, not only ${nameOf(name, value)}`} className="-mr-1 rounded-sm p-0.5 hover:bg-accent">
                  <X aria-hidden="true" className="size-3.5" />
                </Link>
              </Badge>
            </li>
          ))}
        </ul>
      )}
      {report.note ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          {report.note}
        </p>
      ) : <Numbers report={report} href={href} chosen={chosen} first={first} />}
    </div>
  )
}

function Numbers({ report, href, chosen, first }: ComponentProps<typeof ReportView>) {
  const periodName = REPORT_PERIODS.find((p) => p.value === report.period)!.label
  return (
    <>
      <StatCards report={report} periodName={periodName} />
      <ChartCard days={report.days} before={report.daysBefore} period={report.period} periodName={periodName} />
      <Parts report={report} href={href} chosen={chosen} first={first} />
      <p className="max-w-[640px] text-[13px] text-muted-foreground">
        Counted from the server{"'"}s log. Requests are everything that was asked for, such as pages, pictures
        and scripts. Visitors and page views leave out robots and browsers that ask not to be tracked.
      </p>
    </>
  )
}
