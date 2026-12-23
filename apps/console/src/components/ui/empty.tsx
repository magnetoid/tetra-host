import type { LucideIcon } from "lucide-react"
import type { ReactNode } from "react"

/** What a page says while it has nothing to show, and the first thing to do about it. */
export function Empty({ icon: Icon, title, children, action }: {
  icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode
}) {
  return (
    <div className="grid justify-items-center gap-1 rounded-2xl border border-dashed border-border px-6 py-12 text-center">
      <span className="mb-2.5 grid size-10 place-items-center rounded-lg bg-muted text-muted-foreground">
        <Icon aria-hidden="true" className="size-5" />
      </span>
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-[420px] text-balance wrap-anywhere text-muted-foreground">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
