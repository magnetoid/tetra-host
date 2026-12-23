import Link from "next/link"
import { unstable_rethrow } from "next/navigation"
import { Suspense, type ReactNode } from "react"

import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import type { Health, PlatformOverview, Staff } from "@/contract/platform"
import { api } from "@/lib/api-server"
import { CountUp } from "@/components/ui/count-up"
import { formatUsd } from "@/lib/format"
import { HEALTH } from "@/lib/health-words"

import { TeamActions } from "./team-actions"
import { PROVIDER } from "./words"

const ROWS = "-my-1 divide-y divide-border"

/** `wide` ones take a whole line. */
function Part({ id, title, more, wide, children }: { id: string; title: string; more?: ReactNode; wide?: boolean; children: ReactNode }) {
  return (
    <Card aria-labelledby={id} className={wide ? "@2xl:col-span-2" : undefined}>
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 id={id} className="text-base font-semibold">{title}</h2>
        {more}
      </div>
      {children}
    </Card>
  )
}

function Numbers({ of }: { of: [string, string | number][] }) {
  return (
    <dl className="flex flex-wrap gap-x-8 gap-y-3">
      {of.map(([term, value]) => (
        <div key={term}>
          <dt className="text-[13px] text-muted-foreground">{term}</dt>
          <dd className="text-lg font-medium tabular-nums"><CountUp text={String(value)} /></dd>
        </div>
      ))}
    </dl>
  )
}

/** Things with a state in words. Null when they couldn't be asked. */
function States({ what, of }: { what: string; of: { name: string; state: string; good: boolean; detail: string }[] | null }) {
  if (!of) return <p className="text-muted-foreground">{`${what} couldn't be loaded.`}</p>
  return (
    <ul className={ROWS}>
      {of.map(({ name, state, good, detail }) => (
        <li key={name} className="flex items-start gap-x-4 py-2.5">
          <div className="min-w-0 flex-1">
            <p className="font-medium">{name}</p>
            <p className="text-[13px] wrap-anywhere text-muted-foreground">{detail}</p>
          </div>
          <Badge tone={good ? "ok" : "warn"}>{state}</Badge>
        </li>
      ))}
    </ul>
  )
}

/** The answer, or null when it failed. The page still shows without it. */
async function answerTo<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path)
  } catch (error) {
    // Leading to the sign-in is not a failure.
    unstable_rethrow(error)
    console.error(error)
    return null
  }
}

async function HealthStates() {
  const health = await answerTo<Health>("/status")
  return (
    <States what="Health" of={health && health.components.map((c) => ({
      name: c.name, detail: c.detail, state: HEALTH[c.status] ?? c.status, good: c.status === "operational",
    }))} />
  )
}

async function ProviderStates() {
  const staff = await answerTo<Staff>("/admin")
  return (
    <States what="Providers" of={staff && staff.providers.map((p) => ({
      name: p.name, detail: p.detail, state: PROVIDER[p.status] ?? p.status, good: p.status === "connected",
    }))} />
  )
}

const checking = <p className="text-muted-foreground">Checking…</p>

const short = (n: number) => String(Math.round(n * 10) / 10)

export async function PlatformOverviewScreen() {
  const { tenant_status: teams, totals, committed_resources: promised, revenue, ai, pending_tenants, recent_events } =
    await api<PlatformOverview>("/admin/overview")
  const sold = [revenue.resale_total_usd, revenue.margin_total_usd, revenue.resale_30d_usd]
  const spent = [ai.credit_float_usd, ai.spend_30d_usd, ai.requests_30d]

  return (
    <div className="@container">
      <div className="grid gap-4 @2xl:grid-cols-2">
        {pending_tenants.length > 0 && (
          <Part id="waiting" title="Waiting for approval" wide>
            <ul className={ROWS}>
              {pending_tenants.map((team) => (
                <li key={team.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                  <div className="min-w-0 flex-1 basis-[180px]">
                    <p className="truncate font-medium">{team.name}</p>
                    <p className="truncate text-[13px] text-muted-foreground">{team.slug}</p>
                  </div>
                  <TeamActions team={team} />
                </li>
              ))}
            </ul>
          </Part>
        )}
        <Part id="health" title="Health">
          {/* These two ask other servers, which can take a while. */}
          <Suspense fallback={checking}><HealthStates /></Suspense>
        </Part>
        <Part id="providers" title="Providers">
          <Suspense fallback={checking}><ProviderStates /></Suspense>
        </Part>
        <Part id="teams" title="Teams" more={<Link href="/admin/teams" className="text-link hover:underline">All teams</Link>}>
          <Numbers of={[["Active", teams.active], ["Waiting", teams.pending], ["Suspended", teams.suspended], ["Rejected", teams.rejected]]} />
        </Part>
        <Part id="total" title="In total">
          <Numbers of={[["People", totals.admins], ["Apps", totals.apps], ["Databases", totals.databases], ["Plans", totals.plans]]} />
        </Part>
        <Part id="promised" title="Promised to teams">
          <Numbers of={[
            ["vCPU", short(promised.cpu_millicores / 1000)],
            ["Memory", `${short(promised.mem_mb / 1024)} GB`],
            ["Disk", `${short(promised.disk_mb / 1024)} GB`],
          ]} />
        </Part>
        {sold.some(Boolean) && (
          <Part id="sales" title="Sales">
            <Numbers of={[["All time", formatUsd(sold[0])], ["Margin", formatUsd(sold[1])], ["Last 30 days", formatUsd(sold[2])]]} />
          </Part>
        )}
        {spent.some(Boolean) && (
          <Part id="ai" title="AI">
            <Numbers of={[
              ["Credit held for teams", formatUsd(spent[0])], ["Spent in 30 days", formatUsd(spent[1])],
              ["Calls in 30 days", spent[2].toLocaleString("en-US")],
            ]} />
          </Part>
        )}
        <Part id="latest" title="Latest changes" wide more={<Link href="/admin/audit-log" className="text-link hover:underline">Audit log</Link>}>
          {recent_events.length === 0 ? (
            <p className="text-muted-foreground">Nothing has been recorded yet.</p>
          ) : (
            <ul className={ROWS}>
              {recent_events.slice(0, 5).map((e, i) => (
                <li key={`${e.created_at} ${i}`} className="py-2.5 wrap-anywhere">{`${e.actor_email} · ${e.action} · ${e.target}`}</li>
              ))}
            </ul>
          )}
        </Part>
      </div>
    </div>
  )
}
