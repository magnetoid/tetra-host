import { cn } from "@/lib/cn"

import { number } from "./totals"

/** A line without axes. `label` says what it counts. */
export function Sparkline({ label, values, className }: { label: string; values: number[]; className?: string }) {
  const highest = Math.max(1, ...values)
  const points = values.map((v, i) => `${(i / Math.max(1, values.length - 1)) * 300},${50 - (v / highest) * 46}`)
  return (
    <svg
      viewBox="0 0 300 54"
      preserveAspectRatio="none"
      role="img"
      aria-label={`${label}: ${values.map((v) => number.format(v)).join(", ")}`}
      className={cn("text-primary", className)}
    >
      <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}
