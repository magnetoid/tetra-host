import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

/** A part of a page that stands on its own. */
export function Card({ className, ...props }: ComponentProps<"section">) {
  return <section className={cn("min-w-0 rounded-2xl border border-border bg-card p-5 text-card-foreground", className)} {...props} />
}
