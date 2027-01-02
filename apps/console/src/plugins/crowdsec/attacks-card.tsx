import { ShieldOff } from "lucide-react"
import Link from "next/link"

import { StaysCurrent } from "@/components/project/use-refresh-while"
import { Alert } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Empty } from "@/components/ui/empty"
import { PeriodNav, withPeriod } from "@/components/ui/period-nav"
import { Sparkline } from "@/components/ui/sparkline"
import { number, Totals } from "@/components/ui/totals"
import { PERIODS, periodOf, type AnalyticsPeriod } from "@/contract/analytics"
import type { AttackSummary } from "@/contract/attacks"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { formatDayTime, pointName } from "@/lib/format"

import type { SecurityCardProps } from "../registry"
import { AttacksChart } from "./attacks-chart-card"
import { attacksLink, attacksWord, MEANS, targetName, WATCH } from "./words"

const START = "/admin/security"

/** Who was attacked and how, on Security, or in short about one project. */
export async function AttacksCard({ project, searchParams }: SecurityCardProps) {
  const period = project ? "7d" : periodOf(searchParams.period)
  const query = new URLSearchParams({ period, ...(project && { project: project.slug }) })
  const [summary, { person }] = await Promise.all([
    api<AttackSummary>(`/console/security/attacks/summary?${query}`), getCapabilities(),
  ])
  const mayStart = person.role === "platform_admin"
  const mayOpen = person.role !== "member"
  const never = summary.watch.state === "off" && !summary.ever
  if (project) return <OfProject summary={summary} slug={project.slug} mayOpen={mayOpen} never={never} />
  if (never) {
    return (
      <Empty
        icon={ShieldOff} title="Nobody watches for attacks"
        action={mayStart && <Button asChild variant="primary"><Link href={START}>Start watching</Link></Button>}
      >
        {mayStart
          ? "CrowdSec can read the server's log and say who attacks which app. It blocks nobody."
          : "The platform hasn't turned this on yet."}
      </Empty>
    )
  }
  return <Everything summary={summary} period={period} mayStart={mayStart} mayOpen={mayOpen} />
}

function Everything({ summary, period, mayStart, mayOpen }: {
  summary: AttackSummary; period: AnalyticsPeriod; mayStart: boolean; mayOpen: boolean
}) {
  const { watch, points, targets, tried, wholeServer } = summary
  const periodName = PERIODS.find((p) => p.value === period)!.label
  return (
    <section aria-labelledby="attacks" className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <StaysCurrent busy={watch.state === "starting"} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 id="attacks" className="text-lg font-semibold">{wholeServer ? "Attacks on the whole server" : "Attacks on your apps"}</h2>
        <Badge tone={WATCH[watch.state].tone} className="mr-auto">{WATCH[watch.state].name}</Badge>
        <PeriodNav href="/security" period={period} />
      </div>
      <p className="-mt-2 max-w-[640px] text-muted-foreground">
        Robots try this on every site, all day, and being listed here doesn't mean that they got in. They are only watched: nobody is blocked.
      </p>
      {(watch.state === "stopped" || watch.state === "off") && (
        <Alert
          tone={watch.state === "stopped" ? "error" : "warn"}
          title={watch.state === "stopped" ? "Nobody watches for attacks now" : "Watching is turned off"}
          action={mayStart && <Button asChild><Link href={START}>{watch.state === "off" ? "Start watching" : "Open its settings"}</Link></Button>}
        >
          {watch.state === "stopped" && watch.seenAt
            ? `CrowdSec last answered ${formatDayTime(watch.seenAt)}. Newer attacks aren't here. Your apps work as usual.`
            : "Newer attacks aren't here. Your apps work as usual."}
        </Alert>
      )}
      <Totals label="Attacks in numbers" values={[
        ["Attacks", number.format(summary.attacks)], ["From addresses", number.format(summary.addresses)],
        ["Apps attacked", number.format(summary.apps)],
      ]} />
      <AttacksChart points={points.map((p) => ({ name: pointName(p.date, period), attacks: p.attacks }))} each={period === "24h" ? "hour" : "day"} periodName={periodName} />
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 wide:grid-cols-2">
        <Counts
          title="Aimed at" none="Nothing was attacked in this time."
          rows={targets.map((target) => ({
            key: `${target.account} ${target.app} ${target.host}`, name: targetName(target),
            note: [target.host, target.account].filter(Boolean).join(", "), count: target.attacks,
            href: mayOpen && target.host ? withPeriod(attacksLink({ search: target.host }), period) : undefined,
          }))}
        />
        <Counts
          title="What they tried" none="Nobody tried anything in this time."
          rows={tried.map(({ label, attacks }) => ({
            key: label, name: label, note: MEANS[label] ?? "", count: attacks,
            href: mayOpen ? withPeriod(attacksLink({ tried: label }), period) : undefined,
          }))}
        />
      </div>
    </section>
  )
}

function Counts({ title, none, rows }: {
  title: string; none: string; rows: { key: string; name: string; note: string; count: number; href?: string }[]
}) {
  const highest = Math.max(1, ...rows.map((r) => r.count))
  return (
    <Card aria-label={title}>
      <h3 className="mb-3 font-semibold">{title}</h3>
      {rows.length === 0 ? <p className="text-muted-foreground">{none}</p> : (
        <ul className="grid gap-1">
          {rows.map(({ key, name, note, count, href }) => (
            <li key={key} className="relative flex items-baseline gap-3 overflow-hidden rounded-md px-2.5 py-1.5 has-[a:hover]:bg-accent">
              <span aria-hidden="true" className="absolute inset-y-0 left-0 rounded-md bg-chart-1/10" style={{ width: `${(count / highest) * 100}%` }} />
              <span className="relative mr-auto min-w-0">
                {href ? <Link href={href} className="block truncate after:absolute after:inset-0 hover:underline">{name}</Link> : <span className="block truncate">{name}</span>}
                {note && note !== name && <span className="block text-[13px] wrap-anywhere text-muted-foreground">{note}</span>}
              </span>
              <span className="relative tabular-nums">{number.format(count)}<span className="sr-only"> attacks</span></span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function OfProject({ summary, slug, mayOpen, never }: { summary: AttackSummary; slug: string; mayOpen: boolean; never: boolean }) {
  const { watch, attacks, addresses, points, tried } = summary
  return (
    <section aria-label="Attacks" className="min-w-0">
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="mr-auto text-base font-semibold">Attacks in the last 7 days</h2>
        {!never && mayOpen && <Link href={attacksLink({ project: slug })} className="text-link hover:underline">See them all</Link>}
      </div>
      <Card>
        {never ? <p className="text-muted-foreground">Nobody watches for attacks on this server yet.</p> : (
          <>
            <div className="flex items-end gap-6">
              <div className="mr-auto">
                <p className="text-2xl font-semibold tabular-nums tracking-[-0.015em]">{attacksWord(attacks)}</p>
                <p className="text-muted-foreground">
                  {attacks === 0 ? "Nobody attacked this project." : `From ${number.format(addresses)} ${addresses === 1 ? "address" : "addresses"}. Nobody is blocked yet.`}
                </p>
              </div>
              {attacks > 0 && <Sparkline label="Attacks per day, 7 days" values={points.map((p) => p.attacks)} className="h-11 w-28 shrink-0 sm:w-44" />}
            </div>
            {tried.length > 0 && (
              <p className="mt-3 text-[13px] text-muted-foreground">{tried.slice(0, 3).map((t) => `${t.label} ${number.format(t.attacks)}`).join(", ")}</p>
            )}
            {(watch.state === "stopped" || watch.state === "off") && (
              <p className="mt-3 text-[13px] text-status-warn">Nobody watches now, so newer attacks are missing.</p>
            )}
          </>
        )}
      </Card>
    </section>
  )
}
