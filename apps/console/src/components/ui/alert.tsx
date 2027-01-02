import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react"
import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

const TONES = {
  ok: [CircleCheck, "bg-status-ok-soft", "text-status-ok"],
  info: [Info, "bg-status-live-soft", "text-status-live"],
  warn: [TriangleAlert, "bg-status-warn-soft", "text-status-warn"],
  error: [CircleAlert, "bg-status-err-soft", "text-status-err"],
} as const

/** Something to know about the page, with what can be done about it. */
export function Alert({ tone, title, action, live, label, className, children }: {
  tone: keyof typeof TONES
  title?: ReactNode
  action?: ReactNode
  /** Read out when it appears: at once (`alert`), or when there is a pause (`status`). Left out when it was there from the start. */
  live?: "status" | "alert"
  label?: string
  className?: string
  children?: ReactNode
}) {
  const [Icon, fill, ink] = TONES[tone]
  return (
    <div role={live} aria-label={label} className={cn("flex flex-wrap items-start gap-x-3 gap-y-2.5 rounded-lg px-3.5 py-3", fill, className)}>
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", ink)} />
      <div className="min-w-0 flex-1 basis-48 wrap-anywhere">
        {title && <p className="font-medium">{title}</p>}
        {children}
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </div>
  )
}

/** What went wrong with what somebody just did. Nothing at all while nothing did. */
export function Problem({ id, className, children }: { id?: string; className?: string; children?: ReactNode }) {
  if (!children) return null
  return <p id={id} role="alert" className={cn("wrap-anywhere text-status-err", className)}>{children}</p>
}
