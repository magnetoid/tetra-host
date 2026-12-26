import { cn } from "@/lib/cn"

import { number } from "./totals"

type Props = {
  /** What it counts. */
  label: string
  /** Null where it isn't known: the line has a gap there. */
  values: (number | null)[]
  /** How one of them is read aloud. */
  say?: (value: number) => string
  className?: string
}

/** A line without axes. */
export function Sparkline({ label, values, say = number.format, className }: Props) {
  const highest = Math.max(1, ...values.map((v) => v ?? 0))
  const lines: string[][] = [[]]
  values.forEach((v, i) => {
    if (v === null) lines.push([])
    else lines.at(-1)!.push(`${(i / Math.max(1, values.length - 1)) * 300},${50 - (v / highest) * 46}`)
  })
  return (
    <svg
      viewBox="0 0 300 54"
      preserveAspectRatio="none"
      role="img"
      aria-label={`${label}: ${values.map((v) => (v === null ? "unknown" : say(v))).join(", ")}`}
      className={cn("text-primary", className)}
    >
      {lines.filter((points) => points.length > 0).map((points) => (
        <polyline
          key={points[0]}
          // A value on its own is a dot: a line from it to itself, with round ends.
          points={(points.length === 1 ? [points[0], points[0]] : points).join(" ")}
          strokeLinecap="round" strokeWidth={points.length === 1 ? 4 : 2}
          fill="none" stroke="currentColor" vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  )
}
