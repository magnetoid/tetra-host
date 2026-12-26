import { ChevronRight, Database, Globe } from "lucide-react"

import { Sparkline } from "@/components/ui/sparkline"
import { USAGE_PERIODS, type MeasuredUse as Measured, type ProjectUse, type ServiceUse } from "@/contract/usage"
import { cn } from "@/lib/cn"
import { formatSize, formatUsd } from "@/lib/format"

const SMALL = "text-[13px] text-muted-foreground"

const size = (bytes: number) => (bytes === 0 ? "0 MB" : formatSize(bytes))
const dollars = (millionths: number) => formatUsd(millionths / 1_000_000)
/** "1.2 CPU". Small ones get another digit, so that what works isn't shown as nothing. */
function cpus(thousandths: number): string {
  if (thousandths === 0) return "0 CPU"
  if (thousandths < 10) return "under 0.01 CPU"
  return `${(thousandths / 1000).toFixed(thousandths < 100 ? 2 : 1)} CPU`
}

/**
 * What was really used: the five numbers, and then by project. The same for a team and on the page of an account.
 * `heading` is the level that "By project" has on the page.
 */
export function MeasuredUse({ use, heading = "h2" }: { use: Measured; heading?: "h2" | "h4" }) {
  const each = `per ${use.period === "24h" ? "hour" : "day"}, ${USAGE_PERIODS.find((p) => p.value === use.period)?.label}`
  const { memory, cpu, disk, traffic, ai } = use
  return (
    <div className="@container grid grid-cols-[minmax(0,1fr)] gap-9">
      <ul aria-label="Used" className="grid grid-cols-2 gap-3 @2xl:grid-cols-3 @5xl:grid-cols-5 @5xl:gap-4">
        <Tile name="Memory" value={memory.average} say={size} by={memory.by} each={`Memory ${each}`}
          none="Not measured in this time" note={memory.most !== null && `on average, ${size(memory.most)} at most`} />
        <Tile name="Processor" value={cpu.average} say={cpus} by={cpu.by} each={`Processor ${each}`}
          none="Not measured in this time" note="on average" />
        <Tile name="Disk" value={disk.now} say={size} by={disk.by} each={`Disk ${each}`} none="Not measured yet"
          note={disk.missing === 0 ? "now" : `now, ${disk.missing} ${disk.missing === 1 ? "service isn't" : "services aren't"} measured yet`} />
        <Tile name="Traffic" value={traffic.total} say={size} by={traffic.by} each={`Traffic ${each}`}
          none="Not counted yet" note="sent to visitors" />
        {ai.total !== null && <Tile name="AI" value={ai.total} say={dollars} by={ai.by} each={`AI ${each}`} none="" note="charged" />}
      </ul>
      <ByProject use={use} heading={heading} />
    </div>
  )
}

function Tile({ name, value, say, by, each, none, note }: {
  name: string; value: number | null; say: (value: number) => string; by: (number | null)[]; each: string; none: string; note: string | false
}) {
  return (
    <li className="flex min-w-0 flex-col rounded-2xl border border-border bg-card p-4 @2xl:p-5">
      <div className={SMALL}>{name}</div>
      {value === null ? <p className="mt-1 text-muted-foreground">{none}</p> : (
        <>
          <div className="mt-0.5 text-xl font-semibold tabular-nums tracking-[-0.015em] @2xl:text-2xl">{say(value)}</div>
          {note && <div className={SMALL}>{note}</div>}
          {by.length > 0 && <Sparkline label={each} values={by} say={say} className="mt-auto h-12 w-full pt-3" />}
        </>
      )}
    </li>
  )
}

const COLUMNS = "grid grid-cols-4 gap-x-3 gap-y-1.5 px-4 @2xl:grid-cols-[minmax(0,1fr)_repeat(4,104px)] @2xl:items-center @2xl:gap-x-4"
const VALUES = [["memory", "Memory", size], ["cpu", "Processor", cpus], ["disk", "Disk", size], ["traffic", "Traffic", size]] as const

function Values({ of }: { of: Pick<ProjectUse, "memory" | "cpu" | "disk" | "traffic"> }) {
  return VALUES.map(([key, name, say]) => {
    const value = of[key]
    return (
      <span key={key} className="min-w-0 tabular-nums @2xl:text-right">
        {/* Where there is no room for the titles above, each number has its own. */}
        <span className="block text-xs text-muted-foreground @2xl:sr-only">{name} </span>
        {value === null ? <span className="text-muted-foreground"><span aria-hidden="true">-</span><span className="sr-only">unknown</span></span> : say(value)}
      </span>
    )
  })
}

function ByProject({ use: { projects, removed }, heading: Heading }: { use: Measured; heading: "h2" | "h4" }) {
  if (projects.length === 0 && !removed) return <p className="text-muted-foreground">There are no apps yet.</p>
  return (
    <section aria-labelledby="use-by-project">
      <Heading id="use-by-project" className="mb-3 text-base font-semibold">By project</Heading>
      <div className="overflow-hidden rounded-2xl border border-border bg-card">
        <div aria-hidden="true" className={cn(COLUMNS, SMALL, "hidden border-b border-border py-2.5 @2xl:grid")}>
          <span>Project</span>
          {VALUES.map(([key, name]) => <span key={key} className="text-right">{name}</span>)}
        </div>
        <div className="divide-y divide-border">
          {projects.map((project, i) => <Project key={project.slug} project={project} open={i === 0} />)}
          {removed && (
            <div className={cn(COLUMNS, "py-3 text-muted-foreground")}>
              <span className="col-span-4 @2xl:col-span-1">Removed since</span>
              <Values of={{ ...removed, disk: null }} />
            </div>
          )}
        </div>
      </div>
      <p className={cn("mt-3 max-w-[720px]", SMALL)}>
        Memory and processor are measured every five minutes, and shown on average. Disk is what apps and databases keep in
        their volumes, measured once a day.
      </p>
    </section>
  )
}

function Project({ project, open }: { project: ProjectUse; open: boolean }) {
  return (
    <details open={open} className="group">
      <summary className={cn(COLUMNS, "cursor-pointer list-none py-3 hover:bg-sidebar [&::-webkit-details-marker]:hidden")}>
        <span className="col-span-4 flex min-w-0 items-center gap-2 font-medium @2xl:col-span-1">
          <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" />
          <span className="truncate">{project.name}</span>
        </span>
        <Values of={project} />
      </summary>
      <ul aria-label={`Services of ${project.name}`} className="pb-2">
        {project.services.map((service) => <Service key={service.ref} service={service} />)}
      </ul>
    </details>
  )
}

function Service({ service }: { service: ServiceUse }) {
  const Icon = service.kind === "database" ? Database : Globe
  return (
    <li className={cn(COLUMNS, "py-2")}>
      <span className="col-span-4 flex min-w-0 items-center gap-2 @2xl:col-span-1 @2xl:pl-6">
        <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
        <span className="truncate">{service.name}</span>
        {service.environment !== "Production" && <span className={cn("shrink-0", SMALL)}>{service.environment}</span>}
      </span>
      <Values of={service} />
    </li>
  )
}
