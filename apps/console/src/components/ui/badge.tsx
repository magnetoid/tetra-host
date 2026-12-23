import { cva, type VariantProps } from "class-variance-authority"
import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

const badgeVariants = cva(
  "inline-flex w-fit shrink-0 items-center gap-1.5 rounded-md px-2 py-0.5 text-[12px] font-medium whitespace-nowrap",
  {
    variants: {
      tone: {
        ok: "bg-status-ok-soft text-status-ok",
        warn: "bg-status-warn-soft text-status-warn",
        error: "bg-status-err-soft text-status-err",
        live: "bg-status-live-soft text-status-live",
        off: "border border-border text-muted-foreground",
      },
    },
    defaultVariants: { tone: "off" },
  },
)

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>

/** The state of something in a word or two. */
export function Badge({ tone, className, ...props }: ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />
}
