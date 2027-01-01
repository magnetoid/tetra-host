import Link from "next/link"

import { PERIODS, type ReportPeriod } from "@/contract/analytics"
import { cn } from "@/lib/cn"

/** `href` with the period, which is left out when it is the usual one. */
export function withPeriod(href: string, period: ReportPeriod): string {
  return period === "7d" ? href : `${href}${href.includes("?") ? "&" : "?"}period=${period}`
}

export function PeriodNav({ href, period, periods = PERIODS }: {
  href: string; period: ReportPeriod; periods?: { value: ReportPeriod; label: string }[]
}) {
  return (
    <nav aria-label="Period" className="inline-flex rounded-lg border border-border p-0.5">
      {periods.map((p) => (
        <Link
          key={p.value}
          href={withPeriod(href, p.value)}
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
  )
}
