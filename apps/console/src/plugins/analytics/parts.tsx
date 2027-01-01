import Link from "next/link"
import type { ReactNode } from "react"

import { Card } from "@/components/ui/card"
import { TabLinks } from "@/components/ui/tab-links"
import { number } from "@/components/ui/totals"
import type { AnalyticsReport, Narrow } from "@/contract/analytics"

import { isNarrowed, reportAddress, type Chosen } from "./report-address"
import { part } from "./stat-cards"

const countries = new Intl.DisplayNames("en", { type: "region" })

/** Two letters that are no country's stay as they are. */
function countryName(code: string): string {
  try {
    return countries.of(code) ?? code
  } catch {
    return code
  }
}

/** What the backend calls the names of a day that were too many to keep. They can't be looked at by themselves. */
const REST = "Other"

const capital = (word: string) => word && word[0].toUpperCase() + word.slice(1)

/** What a name is called for people. */
export function nameOf(what: Narrow | null, label: string): string {
  if (!label || label === "unknown") return "Unknown"
  if (what === "country") return countryName(label)
  if (what === "device") return capital(label)
  return label === "(direct)" ? "Direct or unknown" : label
}

type Part = {
  show: string; name: string; counts: string; empty: string
  rows: (r: AnalyticsReport) => AnalyticsReport["pages"]
  /** What a click on a row narrows the page down to. */
  narrows: Narrow | null
}

const PARTS: Part[] = [
  { show: "pages", name: "Pages", counts: "Page views", rows: (r) => r.pages, narrows: "page", empty: "No pages were opened in this period." },
  { show: "sources", name: "Sources", counts: "Visits", rows: (r) => r.sources, narrows: "source", empty: "No visits in this period." },
  { show: "countries", name: "Countries", counts: "Visitors", rows: (r) => r.countries, narrows: "country", empty: "No visitors in this period." },
  { show: "devices", name: "Devices", counts: "Visitors", rows: (r) => r.devices, narrows: "device", empty: "No visitors in this period." },
  { show: "robots", name: "Robots", counts: "Requests", rows: (r) => r.robots, narrows: null, empty: "No robots in this period." },
  { show: "failed", name: "Failed addresses", counts: "Requests of people", rows: (r) => r.failedAddresses, narrows: null, empty: "Nothing that people asked for failed in this period." },
]

/** What the numbers are made of, one part at a time. `first` is a tab of the page's own, before the others. */
export function Parts({ report, href, chosen, first }: {
  report: AnalyticsReport; href: string; chosen: Chosen; first?: { show: string; name: string; content: ReactNode }
}) {
  const narrowed = isNarrowed(chosen)
  const own = narrowed ? undefined : first
  const offered = PARTS.filter((p) => p.narrows || !narrowed)
  const open = offered.find((p) => p.show === chosen.show) ?? (own ? null : offered[0])
  const usual = own?.show ?? offered[0].show
  const tabs = [...(own ? [own] : []), ...offered].map(({ show, name }) => ({
    name, current: show === (open?.show ?? own?.show),
    href: reportAddress(href, { ...chosen, show: show === usual ? undefined : show }),
  }))
  return (
    <Card aria-label="Details" className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <TabLinks label="Details" tabs={tabs} />
      {open ? <List part={open} report={report} href={href} chosen={chosen} /> : own?.content}
    </Card>
  )
}

function List({ part: { name, counts, rows: rowsOf, narrows, empty }, report, href, chosen }: {
  part: Part; report: AnalyticsReport; href: string; chosen: Chosen
}) {
  const rows = rowsOf(report)
  if (rows.length === 0) return <p className="py-6 text-center text-muted-foreground">{empty}</p>
  const highest = Math.max(...rows.map((r) => r.count))
  const { totals } = report
  const all = {
    pages: totals.pageviews, sources: totals.visits, robots: totals.robots ?? 0,
  }[name.toLowerCase() as "pages" | "sources" | "robots"] ?? (narrows ? totals.visitors : rows.reduce((sum, r) => sum + r.count, 0))
  return (
    <div>
      <div aria-hidden="true" className="flex justify-between px-2.5 pb-1.5 text-[13px] text-muted-foreground"><span>{name}</span><span>{counts}</span></div>
      <ul aria-label={name} className="grid gap-1">
        {rows.map((row) => {
          const label = nameOf(narrows, row.label)
          const chosenAlready = narrows && chosen.only[narrows]
          return (
            <li key={row.label} className="relative flex items-baseline gap-3 overflow-hidden rounded-md px-2.5 py-1.5 has-[a:hover]:bg-accent">
              <span aria-hidden="true" className="absolute inset-y-0 left-0 rounded-md bg-chart-1/10" style={{ width: `${(row.count / highest) * 100}%` }} />
              {narrows && !chosenAlready && row.label !== REST ? (
                <Link
                  // A year is only kept added up, so it can't be narrowed down.
                  href={reportAddress(href, { ...chosen, period: chosen.period === "12m" ? "90d" : chosen.period, only: { ...chosen.only, [narrows]: row.label || "unknown" } })}
                  className="relative mr-auto min-w-0 truncate after:absolute after:inset-0 hover:underline"
                >
                  {label}
                </Link>
              ) : <span className="relative mr-auto min-w-0 truncate">{label}</span>}
              <span className="relative tabular-nums">{number.format(row.count)}</span>
              <span className="relative w-16 shrink-0 text-right text-[13px] text-muted-foreground tabular-nums">{part(row.count, all)}</span>
            </li>
          )
        })}
      </ul>
      {narrows === "country" && (
        <p className="px-2.5 pt-3 text-[13px] text-muted-foreground">
          <a href="https://db-ip.com" target="_blank" rel="noreferrer" className="text-link hover:underline">IP Geolocation by DB-IP</a>
        </p>
      )}
    </div>
  )
}
