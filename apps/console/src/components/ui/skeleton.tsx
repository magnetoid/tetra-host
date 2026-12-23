import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

/** A shimmering bar where text will be. Give it the width of what comes. */
export function Skeleton({ className }: { className?: string }) {
  return <span aria-hidden="true" className={cn("skeleton block h-3.5 rounded-sm", className)} />
}

/** Placeholders for something that is on its way. Screen readers hear the label and skip the bars. */
export function Loading({ label = "Loading", className, children }: { label?: string; className?: string; children: ReactNode }) {
  return (
    <div role="status" className={cn("grid gap-2 py-1", className)}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  )
}
