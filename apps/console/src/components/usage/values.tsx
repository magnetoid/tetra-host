import type { ServiceUse } from "@/contract/usage"
import { cn } from "@/lib/cn"
import { formatSize } from "@/lib/format"

export const size = (bytes: number) => (bytes === 0 ? "0 MB" : formatSize(bytes))

/** "1.2 CPU". Small ones get another digit, so that what works isn't shown as nothing. */
export function cpus(thousandths: number): string {
  if (thousandths === 0) return "0 CPU"
  if (thousandths < 10) return "under 0.01 CPU"
  return `${(thousandths / 1000).toFixed(thousandths < 100 ? 2 : 1)} CPU`
}

export type What = "memory" | "memoryMost" | "cpu" | "disk" | "traffic"
const HOW: Record<What, [name: string, say: (value: number) => string]> = {
  memory: ["Memory", size], memoryMost: ["Most at once", size], cpu: ["Processor", cpus], disk: ["Disk", size], traffic: ["Traffic", size],
}

/** The titles above rows of `Values`, where there is room for them. */
export const Titles = ({ shown }: { shown: readonly What[] }) =>
  shown.map((what) => <span key={what} className="text-right">{HOW[what][0]}</span>)

/** Numbers of one row. A dash is unknown, and nothing at all is a number that makes no sense there. */
export function Values({ of, shown, named = false }: {
  of: Partial<Pick<ServiceUse, What>>
  shown: readonly What[]
  /** Each with its own title, also where there is room for titles above. */
  named?: boolean
}) {
  return shown.map((what) => {
    const [name, say] = HOW[what]
    const value = of[what]
    return (
      <span key={what} className={cn("min-w-0 tabular-nums", !named && "@2xl:text-right")}>
        {value !== undefined && (
          <>
            {/* Where there is no room for the titles above, each number has its own. */}
            <span className={cn("block text-xs text-muted-foreground", !named && "@2xl:sr-only")}>{name} </span>
            {value === null ? <span className="text-muted-foreground"><span aria-hidden="true">-</span><span className="sr-only">unknown</span></span> : say(value)}
          </>
        )}
      </span>
    )
  })
}
