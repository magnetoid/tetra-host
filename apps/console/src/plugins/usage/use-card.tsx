import { Database, Globe } from "lucide-react"
import Link from "next/link"

import { Card } from "@/components/project/card"
import { Titles, Values, type What } from "@/components/usage/values"
import type { ServiceUse, UseCard as Use } from "@/contract/usage"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { cn } from "@/lib/cn"

import type { UseCardProps } from "../registry"

const SHOWN: readonly What[] = ["memory", "memoryMost", "cpu", "disk", "traffic"]
const ROW = "grid grid-cols-3 gap-x-3 gap-y-1.5 py-2.5 @2xl:grid-cols-[minmax(0,1fr)_repeat(5,96px)] @2xl:items-center"
const SMALL = "text-[13px] text-muted-foreground"

/** What each service of a project used in the last 24 hours, or one app. */
export async function UseCard({ project, app }: UseCardProps) {
  const limited = isLimited(await getCapabilities())
  return (
    <Card<Use> title="What it uses" project={project} segment="usage" app={app}>
      {({ services, total }) => (
        <>
          {services.some(isMeasured) ? (
            <div className="@container">
              {app ? (
                <div className="grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))] gap-x-3 gap-y-2.5 py-1.5"><Values of={services[0]} shown={SHOWN} named /></div>
              ) : <Services services={services} total={total} />}
            </div>
          ) : <p className="text-muted-foreground">Not measured yet. The first numbers come within a few minutes.</p>}
          <div className="mt-2 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            {!limited && <Link href="/usage?period=24h" className="text-link hover:underline">See all use</Link>}
            <span className={SMALL}>The last 24 hours, memory and processor on average. Disk is measured once a day.</span>
          </div>
        </>
      )}
    </Card>
  )
}

const isMeasured = (service: ServiceUse) => SHOWN.some((what) => service[what] !== null)

function Services({ services, total }: Use) {
  return (
    <>
      <div aria-hidden="true" className={cn(ROW, SMALL, "hidden border-b border-border pt-0 @2xl:grid")}><span /><Titles shown={SHOWN} /></div>
      <ul aria-label="What each service uses" className="divide-y divide-border">
        {services.map((service) => {
          const Icon = service.kind === "database" ? Database : Globe
          return (
            <li key={service.ref} className={ROW}>
              <span className="col-span-3 flex min-w-0 items-center gap-2 @2xl:col-span-1">
                <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
                <span className="truncate">{service.name}</span>
              </span>
              <Values of={service} shown={SHOWN} />
            </li>
          )
        })}
        {total && (
          <li className={cn(ROW, "font-medium")}>
            <span className="col-span-3 @2xl:col-span-1">All together</span>
            <Values of={total} shown={SHOWN} />
          </li>
        )}
      </ul>
    </>
  )
}
