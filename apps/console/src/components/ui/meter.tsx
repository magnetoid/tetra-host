import { cn } from "@/lib/cn"

/** How much of something is used, as a bar. Red from 90 percent. */
export function Meter({ label, used, of, className }: { label: string; used: number; of: number; className?: string }) {
  const percent = of > 0 ? Math.min(100, Math.round((used / of) * 100)) : 0
  const full = percent >= 90
  return (
    <div
      role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      data-full={full || undefined}
      className={cn("h-1.5 w-full overflow-hidden rounded-full bg-muted", className)}
    >
      <div className={cn("h-full origin-left animate-grow-x rounded-full", full ? "bg-status-err" : "bg-primary")} style={{ width: `${percent}%` }} />
    </div>
  )
}
