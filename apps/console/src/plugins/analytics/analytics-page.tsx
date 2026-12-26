import { ChartLine } from "lucide-react"
import Link from "next/link"

import { PageHeader } from "@/components/shell/page-header"
import { Empty } from "@/components/ui/empty"
import { PERIODS, periodOf, type AllAnalytics, type AnalyticsPeriod, type ProjectVisitors } from "@/contract/analytics"
import { api } from "@/lib/api-server"
import { projectLink } from "@/lib/project-link"

import type { MenuScreenProps } from "../registry"
import { PeriodNav, withPeriod } from "@/components/ui/period-nav"
import { Sparkline } from "@/components/ui/sparkline"
import { number, Totals } from "@/components/ui/totals"

const COLUMNS = "grid grid-cols-[minmax(0,1fr)_72px_72px] items-baseline gap-x-4 px-2 sm:grid-cols-[minmax(0,1fr)_96px_96px]"

export async function AnalyticsPage({ searchParams }: MenuScreenProps) {
  const period = periodOf(searchParams.period)
  const seen = await api<AllAnalytics>(`/console/analytics?period=${period}`)
  return (
    <>
      <PageHeader title="Analytics">
        <PeriodNav href="/analytics" period={period} />
      </PageHeader>
      {seen.projects.length === 0 ? (
        <Empty icon={ChartLine} title="No apps yet">Requests and visitors are counted for each app in production.</Empty>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-9">
          <Totals label="All apps" values={[
            ["Requests", number.format(seen.requests)], ["Visitors", number.format(seen.visitors)], ["Page views", number.format(seen.pageviews)],
          ]} />
          {seen.projects.map((project) => <ProjectNumbers key={project.slug} project={project} period={period} />)}
        </div>
      )}
    </>
  )
}

function ProjectNumbers({ project, period }: { project: ProjectVisitors; period: AnalyticsPeriod }) {
  const { slug, name, apps } = project
  const heading = `visitors-of-${slug}`
  const label = PERIODS.find((p) => p.value === period)!.label
  return (
    <section aria-labelledby={heading}>
      <div className="flex items-end gap-4 pr-2 pb-3">
        <div className="mr-auto min-w-0">
          <h2 id={heading} className="truncate text-base font-semibold">
            <Link href={withPeriod(projectLink(slug, "analytics"), period)} className="hover:underline">{name}</Link>
          </h2>
          <p className="text-muted-foreground tabular-nums">
            <span>{number.format(project.visitors)} {project.visitors === 1 ? "visitor" : "visitors"}</span>
            {apps.length > 1 && <span>, added up from its {apps.length} apps</span>}
          </p>
        </div>
        <Sparkline
          label={`Visits per ${period === "24h" ? "hour" : "day"}, ${label}`} values={project.days}
          className="h-9 w-28 shrink-0 sm:w-44"
        />
      </div>
      <div aria-hidden="true" className={`${COLUMNS} pb-1.5 text-[13px] text-muted-foreground`}>
        <div>App</div><div className="text-right">Visitors</div><div className="text-right">Page views</div>
      </div>
      <ul aria-label={`Apps of ${name}`} className="border-t border-border">
        {apps.map((app) => (
          <li key={app.name} className={`${COLUMNS} relative border-b border-border py-3 hover:bg-sidebar`}>
            <div className="min-w-0">
              {/* The link covers the whole row. */}
              <Link href={withPeriod(projectLink(slug, "analytics", { app: app.name }), period)} className="block truncate font-medium after:absolute after:inset-0">
                {app.name}
              </Link>
              <div className="truncate text-[13px] text-muted-foreground">{app.address || "No address yet"}</div>
            </div>
            {app.counted ? (
              <>
                <div className="text-right tabular-nums">
                  {number.format(app.visitors)}<span className="sr-only"> visitors</span>
                </div>
                <div className="text-right text-muted-foreground tabular-nums">
                  {number.format(app.pageviews)}<span className="sr-only"> page views</span>
                </div>
              </>
            ) : (
              <p className="col-span-2 text-right text-[13px] text-balance text-muted-foreground">
                Not counted yet.<span className="max-sm:sr-only"> Starts with its next deployment.</span>
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
