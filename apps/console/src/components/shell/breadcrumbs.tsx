import Link from "next/link"
import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

import { LinkLabel } from "./link-label"

/** Without `href` it is the page that is open. `menu` leads to others of the same kind. */
export type Step = { label: string; href?: string; menu?: ReactNode }

/** Where the page is, each step a way back. On a phone a first step alone says nothing that the page doesn't. */
export function Breadcrumbs({ steps }: { steps: Step[] }) {
  return (
    <nav aria-label="Breadcrumbs" className={cn("min-w-0 text-[13px] max-wide:pt-2", steps.length === 1 && "max-wide:hidden")}>
      <ol className="flex min-w-0 flex-wrap items-center gap-y-0.5 wide:flex-nowrap">
        {steps.map(({ label, href, menu }, i) => (
          <li key={i} className="flex max-w-full min-w-0 items-center">
            {i > 0 && <span aria-hidden="true" className="px-1 text-muted-foreground/60">/</span>}
            {href
              ? <Link href={href} title={label} className="truncate rounded-md px-1.5 py-1 text-muted-foreground hover:bg-accent hover:text-foreground"><LinkLabel>{label}</LinkLabel></Link>
              : <span aria-current="page" title={label} className="truncate px-1.5 py-1 font-medium">{label}</span>}
            {menu}
          </li>
        ))}
      </ol>
    </nav>
  )
}
