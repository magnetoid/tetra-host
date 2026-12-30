import { PERIODS } from "@/contract/analytics"
import { usagePeriodOf, type MeasuredUse, type ProjectUse, type ServiceUse, type UseCard } from "@/contract/usage"

import { isPluginOn } from "./resolve"
import type { Store, StoredProject, StoredService } from "./store"

const MB = 1024 ** 2
const HOUR = 3_600_000
const UPS_AND_DOWNS = [0.4, 0.55, 0.3, 0.8, 0.65, 1, 0.7, 0.2, 0.5, 0, 0.6]

type Runs = { slug: string; name: string; services: Pick<ServiceUse, "name" | "ref" | "kind" | "environment">[] }

/** Whose projects these are. Those of other accounts have one app each. */
function projectsOf(store: Store, team: string): Runs[] {
  if (team !== store.team.slug) {
    return (store.platform.accounts.projects[team] ?? []).map(({ slug, name }) => ({
      slug, name, services: [{ name: "site", ref: `${slug}-site`, kind: "app", environment: "Production" }],
    }))
  }
  return store.projects.map((project) => ({
    slug: project.slug, name: project.name,
    services: servicesOf(project),
  }))
}

const servicesOf = (project: StoredProject): Runs["services"] =>
  project.services.map((s) => ({
    name: s.name, ref: refOf(project, s), kind: s.kind,
    environment: project.environments.find((e) => e.slug === s.env)?.name ?? s.env,
  }))
/** With its id, because an app and a database may have the same name. */
const refOf = (project: StoredProject, { env, id }: StoredService) => `${project.slug}/${env}/${id}`

/**
 * What one service uses over so many hours: made up, but the same each time. `i` is its place in the project. `counted`:
 * whether Analytics is on, which counts the traffic.
 */
function useOf(slug: string, service: Runs["services"][number], i: number, hours: number, counted: boolean): ServiceUse {
  const weight = service.name.length + slug.length + i * 3
  const database = service.kind === "database"
  const memory = (database ? 34 : 11) * weight * MB
  return {
    ...service, memory, memoryMost: Math.round(memory * 1.4), cpu: weight * (database ? 5 : 9),
    disk: (database ? 210 : 24) * weight * MB, traffic: database || !counted ? null : weight * hours * 2 * MB,
  }
}

const add = (values: (number | null)[]) => {
  const known = values.filter((v) => v !== null)
  return known.length ? known.reduce((sum, v) => sum + v, 0) : null
}

/** Made up, but the same each time, and the parts add up. */
export function teamsUse(store: Store, team: string, asked: string | null, now: Date): MeasuredUse {
  const period = usagePeriodOf(asked)
  const { points } = PERIODS.find((p) => p.value === period)!
  const hourly = period === "24h"
  const dates = Array.from({ length: points }, (_, i) => {
    const at = new Date(now.getTime() - (points - 1 - i) * (hourly ? HOUR : 24 * HOUR)).toISOString()
    return hourly ? `${at.slice(0, 13)}:00:00Z` : at.slice(0, 10)
  })
  const counted = isPluginOn(store, "analytics", team)
  const projects = projectsOf(store, team).filter((p) => p.services.length > 0).map((project): ProjectUse => {
    const services = project.services
      .map((service, i) => useOf(project.slug, service, i, points * (hourly ? 1 : 24), counted))
      .sort((a, b) => b.memory! - a.memory!)
    const sum = (key: "memory" | "cpu" | "disk" | "traffic") => add(services.map((s) => s[key]))
    return { slug: project.slug, name: project.name, memory: sum("memory"), cpu: sum("cpu"), disk: sum("disk"), traffic: sum("traffic"), services }
  }).sort((a, b) => (b.memory ?? 0) - (a.memory ?? 0))

  const all = (key: "memory" | "cpu" | "disk" | "traffic") => add(projects.map((p) => p[key]))
  /** A line around `middle`, or nothing where that isn't known. `from`: where in the ups and downs it starts. */
  const around = (middle: number | null, swing: number, from = 0) =>
    dates.map((_, i) => (middle === null ? null : Math.round(middle * (1 + swing * (UPS_AND_DOWNS[(i + from) % 11] - 0.5)))))
  const [memory, cpu, disk, traffic] = [all("memory"), all("cpu"), all("disk"), all("traffic")]
  const ai = around(hourly ? 9_000 : 210_000, 0.8, 8) as number[]
  return {
    period, dates,
    memory: { average: memory, most: memory && Math.round(memory * 1.4), by: around(memory, 0.3) },
    cpu: { average: cpu, by: around(cpu, 0.9, 3) },
    disk: { now: disk, missing: 0, by: hourly ? [] : dates.map((_, i) => disk && Math.round(disk * (0.9 + (0.1 * (i + 1)) / points))) },
    traffic: { total: traffic, by: around(traffic && traffic / points, 0.8, 6) },
    ai: { total: add(ai), by: ai },
    projects, removed: null,
  }
}

/** The last day of the services that a project lists in one environment, or of one app there. Null when there is no such app. */
export function usedInProject(store: Store, project: StoredProject, env: string, app: string | null): UseCard | null {
  const [counted, databases] = [isPluginOn(store, "analytics"), isPluginOn(store, "databases")]
  const isAsked = ({ kind, name }: StoredService) => (kind === "app" ? app === null || name === app : app === null && databases)
  const asked = project.services.filter((s) => s.env === env && isAsked(s)).map((s) => refOf(project, s))
  if (app !== null && asked.length === 0) return null
  const services = servicesOf(project).map((s, i) => useOf(project.slug, s, i, 24, counted)).filter((s) => asked.includes(s.ref))
  const sum = (key: "memory" | "cpu" | "disk" | "traffic") => add(services.map((s) => s[key]))
  const total = { memory: sum("memory"), cpu: sum("cpu"), disk: sum("disk"), traffic: sum("traffic") }
  return { services, total: services.length > 1 ? total : null }
}
