import Link from "next/link"
import { useId, type ReactNode } from "react"

import { Loading, Skeleton } from "@/components/ui/skeleton"

import { StatusDot } from "./status-dot"

/** One service of a project, whatever its kind. Without `state` when nobody checks how it is. */
export type ServiceRow = {
  name: string
  href: string | null
  detail: ReactNode
  state?: { good: boolean; label: string; /** Something is under way. */ busy?: boolean }
  menu?: ReactNode
}

/** The services of one kind, such as a project's databases or its mail domains. */
export function ServiceGroup({ title, children }: { title: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="border-t border-border pt-3 pb-1">
      <h3 id={id} className="text-[13px] font-medium text-muted-foreground">{title}</h3>
      {children}
    </section>
  )
}

export function ServiceRows({ rows }: { rows: (ServiceRow & { id: string })[] }) {
  return (
    <ul className="rows-arrive divide-y divide-border">
      {rows.map(({ id, name, href, detail, state, menu }) => (
        <li key={id} className="flex items-center gap-3 py-2.5">
          {state ? <StatusDot tone={state.busy ? "live" : state.good ? "ok" : "off"} busy={state.busy} /> : <span className="w-2 shrink-0" />}
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium">
              {href ? <Link href={href} className="hover:underline">{name}</Link> : name}
            </div>
            <div className="text-[13px] wrap-anywhere text-muted-foreground">{detail}</div>
          </div>
          {state && <span className="shrink-0 text-[13px] text-muted-foreground">{state.label}</span>}
          {menu}
        </li>
      ))}
    </ul>
  )
}

/** What a plugin adds to the map. `id` is the key of the card's place, `title` says what kind of service it is. */
export type PluginCards = (Pick<ServiceRow, "name" | "href" | "detail" | "state"> & { id: string; title: string; icon: ReactNode })[]

export function ServiceGroupLoading({ title }: { title: string }) {
  return (
    <ServiceGroup title={title}>
      <div className="py-3"><Loading><Skeleton className="w-2/5" /></Loading></div>
    </ServiceGroup>
  )
}
