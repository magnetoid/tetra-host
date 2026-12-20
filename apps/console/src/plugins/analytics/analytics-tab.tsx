import Link from "next/link"

import { CopyButton } from "@/components/ui/copy-button"
import { LinkMenu } from "@/components/ui/link-menu"
import { PERIODS, periodOf, type Analytics, type AnalyticsCount, type AnalyticsPeriod } from "@/contract/analytics"
import { api } from "@/lib/api-server"
import { cn } from "@/lib/cn"
import { formatDay, formatSeconds } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

const number = new Intl.NumberFormat("en-GB")

/** "14 Dec", or "14:00" for the hours of the last day. */
function pointName(date: string, period: AnalyticsPeriod): string {
  if (period !== "24h") return formatDay(date)
  const at = new Date(date.includes("T") || date.endsWith("Z") ? date : `${date.replace(" ", "T")}Z`)
  return `${String(at.getUTCHours()).padStart(2, "0")}:00`
}

const REFERRER: Record<string, string> = { "(direct)": "Direct or unknown" }

export async function AnalyticsTab({ project, app, searchParams }: ProjectScreenProps) {
  const { slug, mainApp } = project
  const env = project.environment.slug
  const period = periodOf(searchParams.period)
  const query = new URLSearchParams({ env, ...(app && { app }), period })
  const seen = await api<Analytics>(`/console/projects/${encodeURIComponent(slug)}/analytics?${query}`)
  const apps = project.services.filter((s) => s.kind === "app")
  const link = (to: { app?: string | null; period?: AnalyticsPeriod }) => {
    const href = projectLink(slug, "analytics", { env, app: to.app ?? app, mainApp })
    const chosen = to.period ?? period
    return chosen === "7d" ? href : `${href}${href.includes("?") ? "&" : "?"}period=${chosen}`
  }

  return (
    <div className="grid gap-8">
      <div className="flex flex-wrap items-center gap-3">
        {apps.length > 1 && (
          <LinkMenu
            label="App"
            options={apps.map((a) => ({ label: a.name, href: link({ app: a.name }), current: a.name === app }))}
          />
        )}
        <nav aria-label="Period" className="inline-flex rounded-lg border border-border p-0.5">
          {PERIODS.map((p) => (
            <Link
              key={p.value}
              href={link({ period: p.value })}
              aria-current={p.value === period ? "page" : undefined}
              className={cn(
                "rounded-md px-3 py-1 text-[13px] text-muted-foreground hover:text-foreground",
                "aria-[current]:bg-muted aria-[current]:font-medium aria-[current]:text-foreground",
              )}
            >
              {p.label}
            </Link>
          ))}
        </nav>
      </div>

      {seen.note ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          {seen.note}
        </p>
      ) : (
        <>
          <ul aria-label="Totals" className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-4">
            {[
              ["Visitors", number.format(seen.visitors)],
              ["Page views", number.format(seen.pageviews)],
              ["Left after one page", `${seen.bounceRate}%`],
              ["Average visit", seen.visits ? formatSeconds(seen.averageSeconds) : "None yet"],
            ].map(([label, value]) => (
              <li key={label}>
                <div className="text-[13px] text-muted-foreground">{label}</div>
                <div className="text-2xl font-semibold tabular-nums tracking-[-0.015em]">{value}</div>
              </li>
            ))}
          </ul>

          <DayChart seen={seen} />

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

      {seen.snippet && (
        <section className="max-w-[720px]">
          <h3 className="text-base font-semibold">How visits are counted</h3>
          <p className="mt-1 text-muted-foreground">
            A small script on your site counts visits, without cookies. If the numbers stay at 0, add it to the
            head of every page.
          </p>
          <div className="mt-3 flex items-start gap-2">
            <code className="block min-w-0 flex-1 overflow-x-auto rounded-lg bg-code px-3 py-2.5 font-mono text-[12px] whitespace-pre text-code-foreground">
              {seen.snippet}
            </code>
            <CopyButton text={seen.snippet} what="tracking script" />
          </div>
        </section>
      )}
    </div>
  )
}

function DayChart({ seen }: { seen: Analytics }) {
  const { days, period } = seen
  const label = PERIODS.find((p) => p.value === period)!.label
  if (days.every((d) => d.pageviews === 0)) {
    return <p className="text-muted-foreground">No page views in the last {label}.</p>
  }
  const highest = Math.max(...days.map((d) => d.pageviews))
  const words = days.map((d) => `${pointName(d.date, period)} ${number.format(d.pageviews)}`).join(", ")
  return (
    <figure>
      <figcaption className="mb-3 flex items-baseline justify-between">
        <span className="font-semibold">Page views {period === "24h" ? "per hour" : "per day"}</span>
        <span className="text-[13px] text-muted-foreground tabular-nums">Highest {number.format(highest)}</span>
      </figcaption>
      <div
        role="img"
        aria-label={`Page views ${period === "24h" ? "per hour" : "per day"}, ${label}: ${words}`}
        className="flex h-40 items-end gap-[3px] border-b border-chart-grid"
      >
        {days.map((d) => (
          <div
            key={d.date}
            title={`${pointName(d.date, period)}: ${number.format(d.pageviews)} page views, ${number.format(d.visits)} visits`}
            className="min-w-0 flex-1 rounded-t-[3px] bg-chart-1/85 transition-colors hover:bg-chart-1"
            style={{ height: `${Math.max(2, (d.pageviews / highest) * 100)}%` }}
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
