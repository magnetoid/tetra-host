import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return (
    <textarea
      spellCheck={false}
      className={cn(
        "min-h-20 min-w-0 rounded-md border border-border bg-background px-2.5 py-2 font-mono text-[13px] placeholder:text-muted-foreground",
        className,
      )}
      {...props}
    />
  )
}
