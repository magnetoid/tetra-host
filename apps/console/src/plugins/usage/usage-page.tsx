import { PageHeader } from "@/components/shell/page-header"
import { Meter } from "@/components/ui/meter"
import type { Usage } from "@/contract/usage"
import { api } from "@/lib/api-server"

const gb = (mb: number) => `${(mb / 1024).toFixed(1)} GB`
const cpus = (millicores: number) => String(Math.round((millicores / 1000) * 10) / 10)

type Row = { what: string; key: string; used: number; limit: number; amount: (used: number, limit: number) => string }

/** A limit of 0 is "none" for what the backend counts against the plan, and "no limit" for the rest. */
const NONE_AT_ZERO: Record<string, string> = {
  apps: "Your plan has no apps",
  mailboxes: "Your plan has no mailboxes",
  mail_storage: "Your plan has no mail storage",
}

function rowsOf(u: Usage): Row[] {
  const count = (used: number, limit: number) => `${used} of ${limit}`
  return [
    { what: "Apps", key: "apps", used: u.apps_used, limit: u.apps_limit, amount: count },
    { what: "Memory", key: "mem", used: u.mem_mb_used, limit: u.mem_mb_limit, amount: (a, b) => `${gb(a)} of ${gb(b)}` },
    { what: "Processor", key: "cpu", used: u.cpu_millicores_used, limit: u.cpu_millicores_limit, amount: (a, b) => `${cpus(a)} of ${cpus(b)} CPUs` },
    { what: "Disk", key: "disk", used: u.disk_mb_used, limit: u.disk_mb_limit, amount: (a, b) => `${gb(a)} of ${gb(b)}` },
    { what: "Domains", key: "domains", used: u.domains_used, limit: u.domains_limit, amount: count },
    { what: "Mailboxes", key: "mailboxes", used: u.mailboxes_used, limit: u.mailboxes_limit, amount: count },
    {
      what: "Mail storage", key: "mail_storage", used: u.mail_storage_mb_used, limit: u.mail_storage_mb_limit,
      amount: (a, b) => `${gb(a)} of ${gb(b)}`,
    },
  ]
}

/** What the team uses against its plan. Only what the plan stops at is said to stop. */
export async function UsagePage() {
  const usage = await api<Usage>("/usage")
  return (
    <>
      <PageHeader title="Usage" />
      <p className="mb-6 text-muted-foreground">
        {usage.plan_name ? `Your plan is ${usage.plan_name}.` : "Your team has no plan yet, so the free limits apply."}
      </p>
      <ul aria-label="What you use" className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-4">
        {rowsOf(usage).map((row) => {
          const limited = row.limit > 0
          const none = !limited && NONE_AT_ZERO[row.key]
          const enforced = usage.enforced.includes(row.key)
          return (
            <li key={row.key} className="grid content-start gap-2.5 rounded-2xl border border-border bg-card p-5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                <span data-what className="font-medium">{row.what}</span>
                <span className="text-muted-foreground tabular-nums">
                  {limited ? row.amount(row.used, row.limit) : none || `${row.key.includes("storage") || row.key === "mem" || row.key === "disk" ? gb(row.used) : row.used}, no limit`}
                </span>
              </div>
              {limited && <Meter label={row.what} used={row.used} of={row.limit} />}
              {limited && enforced && <p className="text-[13px] text-muted-foreground">New apps stop at the limit.</p>}
            </li>
          )
        })}
      </ul>
      <p className="mt-4 max-w-[720px] text-[13px] text-muted-foreground">
        Memory, processor and disk are what your apps may use at most, added up. Ask for a larger plan when a bar turns red.
      </p>
    </>
  )
}
