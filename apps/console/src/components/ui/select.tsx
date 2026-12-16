import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

/** The browser's own choice list, which works the same everywhere, also on a phone. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <select
      className={cn("h-9 min-w-0 rounded-md border border-border bg-background px-2", className)}
      {...props}
    />
  )
}
