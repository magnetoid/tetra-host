import type { NumberSource } from "@/components/project/number-source"
import { withPeriod } from "@/components/ui/period-nav"
import { number } from "@/components/ui/totals"
import { PERIODS, type AllAnalytics } from "@/contract/analytics"

const addUp = (lines: number[][]) => (lines[0] ?? []).map((_, i) => lines.reduce((sum, line) => sum + line[i], 0))

/** A project counts as soon as one of its apps does. */
export const projectNumbers: NumberSource<AllAnalytics> = {
  path: (period) => `/console/analytics?period=${period}`,
  numbers({ projects, visitors, requests }, period) {
    const counted = projects.filter((project) => project.apps.some((app) => app.counted))
    const each = `per ${period === "24h" ? "hour" : "day"}, ${PERIODS.find((p) => p.value === period)!.label}`
    const href = withPeriod("/analytics", period)
    const say = (value: number) => (counted.length > 0 ? number.format(value) : null)
    return {
      totals: [
        { name: "Visitors", value: say(visitors), line: addUp(counted.map((p) => p.days)), label: `Visits ${each}`, href },
        { name: "Requests", value: say(requests), line: addUp(counted.map((p) => p.requestsBy)), label: `Requests ${each}`, href },
      ],
      rows: Object.fromEntries(counted.map((project) => [project.slug, {
        value: number.format(project.visitors),
        sort: project.visitors,
        line: project.days,
        label: `Visits ${each}`,
        phone: `${number.format(project.visitors)} ${project.visitors === 1 ? "visitor" : "visitors"}`,
      }])),
    }
  },
}
