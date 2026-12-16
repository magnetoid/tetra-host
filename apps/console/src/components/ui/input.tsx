import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(
        "h-9 min-w-0 rounded-md border border-border bg-background px-2.5 placeholder:text-muted-foreground aria-invalid:border-status-err",
        className,
      )}
      {...props}
    />
  )
}
