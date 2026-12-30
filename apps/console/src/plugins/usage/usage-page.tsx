import { PageHeader } from "@/components/shell/page-header"
import { Meter } from "@/components/ui/meter"
import { PeriodNav } from "@/components/ui/period-nav"
import { MeasuredUse } from "@/components/usage/measured-use"
import { USAGE_PERIODS, usagePeriodOf, type MeasuredUse as Measured, type Usage } from "@/contract/usage"
import { api } from "@/lib/api-server"

import type { MenuScreenProps } from "../registry"

/** What the team really uses, and below it what its plan allows. */
export async function UsagePage({ searchParams }: MenuScreenProps) {
  const period = usagePeriodOf(searchParams.period)
  const [use, plan] = await Promise.all([api<Measured>(`/console/usage?period=${period}`), api<Usage>("/usage")])
  return (
    <>
      <PageHeader title="Usage">
        <PeriodNav href="/usage" period={period} periods={USAGE_PERIODS} />
      </PageHeader>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-9">
        <MeasuredUse use={use} linked />
        <YourPlan plan={plan} />
      </div>
    </>
  )
}

const gb = (mb: number) => `${(mb / 1024).toFixed(1)} GB`

type Row = { what: string; key: string; used: number | null; limit: number; say: (n: number) => string; none: string }

/** A limit of 0 is "none" for what the backend counts against the plan, and "no limit" for domains. */
function rowsOf(u: Usage): Row[] {
  return [
    { what: "Apps", key: "apps", used: u.apps_used, limit: u.apps_limit, say: String, none: "Your plan has no apps" },
    { what: "Domains", key: "domains", used: u.domains_used, limit: u.domains_limit, say: String, none: `${u.domains_used}, no limit` },
    { what: "Mailboxes", key: "mailboxes", used: u.mailboxes_used, limit: u.mailboxes_limit, say: String, none: "Your plan has no mailboxes" },
    {
      what: "Mail storage", key: "mail_storage", used: u.mail_storage_mb_used, limit: u.mail_storage_mb_limit, say: gb,
      none: "Your plan has no mail storage",
    },
  ]
}

function amount({ used, limit, say, none }: Row): string {
  if (limit <= 0) return none
  return used === null ? `Unknown, ${say(limit)} allowed` : `${say(used)} of ${say(limit)}`
}

function YourPlan({ plan }: { plan: Usage }) {
  return (
    <section aria-labelledby="your-plan">
      <h2 id="your-plan" className="text-base font-semibold">Your plan</h2>
      <p className="mb-3 text-muted-foreground">{plan.plan_name || "Your team has no plan yet, so the free limits apply."}</p>
      <ul aria-label="What your plan allows" className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,240px),1fr))] gap-x-8 gap-y-5">
        {rowsOf(plan).map((row) => (
          <li key={row.key} className="grid content-start gap-2">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
              <span data-what className="font-medium">{row.what}</span>
              <span className="text-muted-foreground tabular-nums">{amount(row)}</span>
            </div>
            {row.limit > 0 && row.used !== null && <Meter label={row.what} used={row.used} of={row.limit} />}
            {row.limit > 0 && plan.enforced.includes(row.key) && (
              <p className="text-[13px] text-muted-foreground">New apps stop at the limit.</p>
            )}
          </li>
        ))}
      </ul>
      {plan.mailboxes_used === null && (plan.mailboxes_limit > 0 || plan.mail_storage_mb_limit > 0) && (
        <p className="mt-4 text-[13px] text-muted-foreground">{"The mail server didn't answer, so its numbers aren't known now."}</p>
      )}
    </section>
  )
}
