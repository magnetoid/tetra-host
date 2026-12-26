import { Suspense } from "react"

import { LinkMenu } from "@/components/ui/link-menu"
import { PERIODS, periodOf, type Analytics, type AnalyticsCount, type AnalyticsPeriod } from "@/contract/analytics"
import { api } from "@/lib/api-server"
import { formatDay, formatSeconds, formatSize } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { CloudflareNumbers } from "./cloudflare-numbers"
import { PeriodNav, withPeriod } from "@/components/ui/period-nav"
import { number, Totals } from "@/components/ui/totals"

/** "14 Dec", or "14:00" for the hours of the last day. */
function pointName(date: string, period: AnalyticsPeriod): string {
  if (period !== "24h") return formatDay(date)
  const at = new Date(date.includes("T") || date.endsWith("Z") ? date : `${date.replace(" ", "T")}Z`)
  return `${String(at.getUTCHours()).padStart(2, "0")}:00`
}

/** "21%" of all, and "0.4%" when it is few. */
function part(some: number, all: number): string {
  if (some === 0) return "0%"
  const share = (some / all) * 100
  return share < 0.1 ? "Under 0.1%" : `${share < 1 ? share.toFixed(1) : Math.round(share)}%`
}

const REFERRER: Record<string, string> = { "(direct)": "Direct or unknown" }

export async function AnalyticsTab({ project, app, searchParams }: ProjectScreenProps) {
  const { slug, mainApp } = project
  const env = project.environment.slug
  const period = periodOf(searchParams.period)
  const query = new URLSearchParams({ env, ...(app && { app }), period })
  const seen = await api<Analytics>(`/console/projects/${encodeURIComponent(slug)}/analytics?${query}`)
  const apps = project.services.filter((s) => s.kind === "app")
  const link = (name: string | null) => projectLink(slug, "analytics", { env, app: name, mainApp })

  return (
    <div className="grid gap-8">
      <div className="flex flex-wrap items-center gap-3">
        {apps.length > 1 && (
          <LinkMenu
            label="App"
            options={apps.map((a) => ({ label: a.name, href: withPeriod(link(a.name), period), current: a.name === app }))}
          />
        )}
        <PeriodNav href={link(app)} period={period} />
      </div>

      {seen.note ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          {seen.note}
        </p>
      ) : !seen.counted ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          Nothing counted yet. Requests are counted on the server, so the site needs nothing for it. An app that was
          deployed before the panel could count starts with its next deployment.
        </p>
      ) : (
        <>
          <Totals label="Totals" values={[
            ["Requests", number.format(seen.requests)],
            ["From robots", part(seen.robots, seen.requests)],
            ["Failed", number.format(seen.failed)],
            ["Sent", seen.bytes ? formatSize(seen.bytes) : "Nothing"],
            ["Visitors", number.format(seen.visitors)],
            ["Page views", number.format(seen.pageviews)],
            ["Left after one page", `${seen.bounceRate}%`],
            ["Average visit", seen.visits ? formatSeconds(seen.averageSeconds) : "None yet"],
          ]} />

          <DayChart name="Requests" what="requests" seen={seen} />
          <DayChart name="Page views" what="pageviews" seen={seen} />
          <p className="-mt-3 max-w-[640px] text-[13px] text-muted-foreground">
            Counted from the server{"'"}s log. Requests are everything that was asked for, such as pages, pictures
            and scripts. Visitors and page views leave out robots and browsers that ask not to be tracked.
          </p>

          <div className="grid gap-8 md:grid-cols-2">
            <Ranking title="Top pages" rows={seen.topPages} empty="No pages were opened in this period." />
            <Ranking
              title="Where visitors came from"
              rows={seen.topReferrers.map((r) => ({ ...r, label: REFERRER[r.label] ?? r.label }))}
              empty="No visits in this period."
            />
          </div>
        </>
      )}

      {seen.app && !seen.note && (
        <Suspense fallback={<p className="text-muted-foreground">Asking Cloudflare…</p>}>
          <CloudflareNumbers project={slug} query={query} />
        </Suspense>
      )}
    </div>
  )
}

function DayChart({ seen, name, what }: { seen: Analytics; name: string; what: "requests" | "pageviews" }) {
  const { days, period } = seen
  const label = PERIODS.find((p) => p.value === period)!.label
  if (days.every((d) => d[what] === 0)) {
    return <p className="text-muted-foreground">No {name.toLowerCase()} in the last {label}.</p>
  }
  const highest = Math.max(...days.map((d) => d[what]))
  const words = days.map((d) => `${pointName(d.date, period)} ${number.format(d[what])}`).join(", ")
  return (
    <figure>
      <figcaption className="mb-3 flex items-baseline justify-between">
        <span className="font-semibold">{name} {period === "24h" ? "per hour" : "per day"}</span>
        <span className="text-[13px] text-muted-foreground tabular-nums">Highest {number.format(highest)}</span>
      </figcaption>
      <div
        role="img"
        aria-label={`${name} ${period === "24h" ? "per hour" : "per day"}, ${label}: ${words}`}
        className="flex h-40 items-end gap-[3px] border-b border-chart-grid"
      >
        {days.map((d) => (
          <div
            key={d.date}
            title={`${pointName(d.date, period)}: ${number.format(d[what])} ${name.toLowerCase()}`}
            className="min-w-0 flex-1 rounded-t-[3px] bg-chart-1/85 transition-colors hover:bg-chart-1"
            style={{ height: `${Math.max(2, (d[what] / highest) * 100)}%` }}
          />
        ))}
      </div>
      <div className="mt-1.5 flex justify-between text-[12px] text-chart-axis tabular-nums" aria-hidden="true">
        <span>{pointName(days[0].date, period)}</span>
        <span>{pointName(days.at(-1)!.date, period)}</span>
      </div>
    </figure>
  )
}

function Ranking({ title, rows, empty }: { title: string; rows: AnalyticsCount[]; empty: string }) {
  const highest = Math.max(1, ...rows.map((r) => r.count))
  return (
    <section>
      <h3 className="mb-2 text-base font-semibold">{title}</h3>
      {rows.length === 0 ? (
        <p className="text-muted-foreground">{empty}</p>
      ) : (
        <ul aria-label={title} className="grid gap-1">
          {rows.map((r) => (
            <li key={r.label} className="relative flex justify-between gap-4 overflow-hidden rounded-md px-2.5 py-1.5">
              <span
                aria-hidden="true"
                className="absolute inset-y-0 left-0 bg-chart-1/10"
                style={{ width: `${(r.count / highest) * 100}%` }}
              />
              <span className="relative truncate">{r.label}</span>
              <span className="relative text-muted-foreground tabular-nums">{number.format(r.count)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
