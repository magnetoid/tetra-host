import { unstable_rethrow } from "next/navigation"

import type { NumberSource, Numbers } from "@/components/project/number-source"
import type { AnalyticsPeriod } from "@/contract/analytics"
import { segmentOf } from "@/contract/plugins"
import type { ProjectSummary } from "@/contract/projects"
import { usagePeriodOf } from "@/contract/usage"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { numberSources } from "@/lib/open-screen"
import { requestTime } from "@/lib/request-time"

import type { MenuScreenProps } from "../registry"
import { ProjectList } from "./project-list"

/** The numbers aren't waited for: the list shows first. */
export async function ProjectsScreen({ searchParams }: MenuScreenProps) {
  const period = usagePeriodOf(searchParams.period)
  const [projects, capabilities] = await Promise.all([api<ProjectSummary[]>("/console/projects"), getCapabilities()])
  const columns = projects.length === 0 ? [] : numberSources(capabilities).map(({ item, source }) => ({
    segment: segmentOf(item), label: item.label, numbers: read(source, period),
  }))
  return (
    <ProjectList
      projects={projects} newItems={capabilities.items.new_items} now={requestTime().toISOString()}
      columns={columns} period={period} askOwnerOf={isLimited(capabilities) ? capabilities.team.name : undefined}
    />
  )
}

async function read(source: NumberSource<unknown>, period: AnalyticsPeriod): Promise<Numbers | null> {
  try {
    return source.numbers(await api(source.path(period)), period)
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return null
  }
}
