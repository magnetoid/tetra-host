import Link from "next/link"
import { Fragment, useId, type ComponentProps, type ReactNode } from "react"

import { Loading, Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/cn"

import type { State, Words } from "./service-state"
import { StatusDot } from "./status-dot"

/** One service of a project, whatever its kind. Without `state` when nobody checks how it is. */
export type ServiceRow = {
  name: string
  href: string | null
  detail: ReactNode
  state?: State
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
      {rows.map(({ id, name, href, detail, state, menu }) => {
        // On a narrow screen there is no room for more than a word or two beside the name.
        const long = state && (state.words.length > 1 || state.words.some((w) => w.href))
        return (
          <li key={id} className="flex items-center gap-3 py-2.5">
            {state ? <StatusDot tone={state.tone} busy={state.tone === "live"} /> : <span className="w-2 shrink-0" />}
            <div className={cn("flex min-w-0 flex-1 gap-x-3", long ? "flex-col wide:flex-row wide:items-center" : "items-center")}>
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">
                  {href ? <Link href={href} className="hover:underline">{name}</Link> : name}
                </div>
                <div className="text-[13px] wrap-anywhere text-muted-foreground">{detail}</div>
              </div>
              {state && (
                <div className={cn("shrink-0 text-[13px] text-muted-foreground", long && "wide:max-w-[45%] wide:text-right")}>
                  {state.words.map((said) => <div key={said.text} className="wrap-anywhere"><Said {...said} /></div>)}
                </div>
              )}
            </div>
            {menu}
          </li>
        )
      })}
    </ul>
  )
}

/** One sentence about how something is. What is wrong is red, and leads to where more is told. */
export function Said({ text, href, className, ...link }: Words & Omit<ComponentProps<typeof Link>, "href" | "children">) {
  return href ? <Link href={href} {...link} className={cn("text-status-err underline", className)}>{text}</Link> : text
}

/** All of them in a line, with a dot in front. */
export function StateLine({ tone, words }: State) {
  return (
    <span className="flex min-w-0 items-baseline gap-2">
      <StatusDot tone={tone} busy={tone === "live"} />
      <span className="min-w-0 wrap-anywhere">
        {words.map((said, i) => <Fragment key={said.text}>{i > 0 && ". "}<Said {...said} /></Fragment>)}
      </span>
    </span>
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
