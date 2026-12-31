import type { NumberSource } from "@/components/project/number-source"
import { withPeriod } from "@/components/ui/period-nav"
import { cpus, size } from "@/components/usage/values"
import { USAGE_PERIODS, type MeasuredUse } from "@/contract/usage"

export const projectNumbers: NumberSource<MeasuredUse> = {
  path: (period) => `/console/usage?period=${period}`,
  numbers({ memory, disk, projects }, period) {
    const each = `per ${period === "24h" ? "hour" : "day"}, ${USAGE_PERIODS.find((p) => p.value === period)?.label}`
    const href = withPeriod("/usage", period)
    const say = (bytes: number | null) => (bytes === null ? null : size(bytes))
    return {
      totals: [
        { name: "Memory", value: say(memory.average), line: memory.by, label: `Memory ${each}`, bytes: true, href },
        { name: "Disk", value: say(disk.now), line: disk.by, label: `Disk ${each}`, bytes: true, href },
      ],
      rows: Object.fromEntries(projects.flatMap((project) => (project.memory === null ? [] : [[project.slug, {
        value: size(project.memory),
        ...(project.cpu !== null && { note: cpus(project.cpu) }),
        sort: project.memory,
        phone: `${size(project.memory)} of memory`,
      }]]))),
    }
  },
}
