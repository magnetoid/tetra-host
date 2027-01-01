import type { AllAnalytics, Analytics, AnalyticsCount, AnalyticsReport, AtCloudflare, ReportPeriod } from "@/contract/analytics"
import { PERIODS, periodOf, REPORT_PERIODS, reportPeriodOf } from "@/contract/analytics"

import { csv } from "./csv"
import type { Store, StoredProject } from "./store"

/** Made-up but steady visitor counts: the same project and period always show the same. */
export function visitorsOf(project: StoredProject, env: string, app: string | null, period: string | null, now: Date): Omit<Analytics, "period"> & { period: ReportPeriod } {
  const chosen = reportPeriodOf(period)
  const name = app ?? (env === "production" ? project.mainApp : null) ?? project.services.find((s) => s.env === env && s.kind === "app")?.name ?? null
  const empty = {
    period: chosen, app: name, counted: false, requests: 0, robots: 0, failed: 0, bytes: 0, visitors: 0, pageviews: 0, visits: 0, bounceRate: 0, averageSeconds: 0,
    days: [], topPages: [], topReferrers: [],
  }
  if (!name) return { ...empty, note: "Add an app first. Visitors are counted per app." }
  const { points } = REPORT_PERIODS.find((p) => p.value === chosen)!
  const hourly = chosen === "24h"
  const step = hourly ? 60 * 60 * 1000 : 24 * 60 * 60 * 1000
  const base = (name === project.mainApp ? project.slug : name).length * (hourly ? 3 : 40)
  const days = Array.from({ length: points }, (_, i) => {
    const pageviews = Math.round(base * (0.7 + ((i * 7) % 6) / 10))
    const at = new Date(now.getTime() - (points - 1 - i) * step).toISOString()
    return { date: hourly ? `${at.slice(0, 13)}:00:00Z` : at.slice(0, 10), requests: pageviews * 9, pageviews, visits: Math.round(pageviews / 2.8) }
  })
  const pageviews = days.reduce((sum, d) => sum + d.pageviews, 0)
  const visits = days.reduce((sum, d) => sum + d.visits, 0)
  const requests = pageviews * 9
  const share = (total: number, parts: [string, number][]) => parts.map(([label, f]) => ({ label, count: Math.round(total * f) }))
  return {
    ...empty, note: "", counted: true, requests, robots: Math.round(requests * 0.21), failed: Math.round(requests * 0.0004), bytes: requests * 14_200,
    pageviews, visits, visitors: Math.round(visits * 0.85), bounceRate: 38, averageSeconds: 96, days,
    topPages: share(pageviews, [["/menu", 0.33], ["/", 0.27], ["/opening-hours", 0.2], ["/contact", 0.1]]),
    topReferrers: share(visits, [["(direct)", 0.45], ["google.com", 0.3], ["instagram.com", 0.15]]),
  }
}

/** The zones at Cloudflare that hold the app's own addresses. */
export function atCloudflare(store: Store, project: StoredProject, env: string, app: string | null, period: string | null, now: Date): AtCloudflare {
  const proven = store.addresses.filter((a) => a.step !== "waiting" && a.project === project.slug && a.env === env && a.app === (app ?? project.mainApp))
  const zones = store.zones.filter((z) => proven.some((a) => a.hostname === z.name || a.hostname.endsWith(`.${z.name}`)))
  if (zones.some((z) => z.broken)) return { note: "Cloudflare doesn't answer right now.", domains: [] }
  const points = Math.max(2, periodOf(period) === "24h" ? 1 : PERIODS.find((p) => p.value === periodOf(period))!.points)
  return {
    note: "",
    domains: zones.map((zone) => {
      const days = Array.from({ length: points }, (_, i) => {
        const requests = 3400 + ((i * 7) % 6) * 310
        return { date: new Date(now.getTime() - (points - 1 - i) * 86_400_000).toISOString().slice(0, 10), requests, cached: Math.round(requests * 0.6) }
      })
      const requests = days.reduce((sum, d) => sum + d.requests, 0)
      return {
        domain: zone.name, since: days[0].date, requests, cached: days.reduce((sum, d) => sum + d.cached, 0),
        bytes: requests * 21_000, threats: 3 * points, visitorsADay: 160, days,
      }
    }),
  }
}

export function allVisitors(store: Store, period: string | null, now: Date): AllAnalytics {
  const projects = store.projects.flatMap((project) => {
    const apps = project.services.filter((s) => s.env === "production" && s.kind === "app")
    if (apps.length === 0) return []
    const seen = apps.map((app) => visitorsOf(project, "production", app.name, period, now))
    const sum = (key: "requests" | "visitors" | "pageviews") => seen.reduce((total, one) => total + one[key], 0)
    return [{
      slug: project.slug, name: project.name, requests: sum("requests"), visitors: sum("visitors"), pageviews: sum("pageviews"),
      days: seen[0].days.map((_, i) => seen.reduce((total, one) => total + one.days[i].visits, 0)),
      requestsBy: seen[0].days.map((_, i) => seen.reduce((total, one) => total + one.days[i].requests, 0)),
      apps: apps.map((app, i) => ({
        name: app.name, address: app.name === project.mainApp ? (project.address ?? "") : `${app.name}.apps.example`,
        requests: seen[i].requests, visitors: seen[i].visitors, pageviews: seen[i].pageviews, counted: true,
      })),
    }]
  }).sort((a, b) => a.name.localeCompare(b.name))
  const sum = (key: "requests" | "visitors" | "pageviews") => projects.reduce((total, one) => total + one[key], 0)
  return { period: reportPeriodOf(period), requests: sum("requests"), visitors: sum("visitors"), pageviews: sum("pageviews"), projects }
}

const COUNTRIES: [string, number][] = [["RS", 0.46], ["DE", 0.2], ["US", 0.14], ["AT", 0.09], ["BA", 0.06], ["", 0.05]]
const DEVICES: [string, number][] = [["phone", 0.61], ["computer", 0.33], ["tablet", 0.05], ["", 0.01]]
const PAGES: [string, number][] = [["/menu", 0.33], ["/", 0.27], ["/opening-hours", 0.2], ["/contact", 0.1]]
const SOURCES: [string, number][] = [["(direct)", 0.45], ["google.com", 0.3], ["instagram.com", 0.15]]
const ROBOTS: [string, number][] = [["Googlebot", 0.34], ["GPTBot", 0.22], ["ClaudeBot", 0.15], ["bingbot", 0.09], ["Without a name", 0.05], ["Other", 0.15]]
const FAILED: [string, number][] = [["404 /wp-login.php", 0.6], ["404 /old-menu", 0.25], ["502 /", 0.15]]

const some = (total: number, parts: [string, number][]): AnalyticsCount[] =>
  parts.map(([label, share]) => ({ label, count: Math.round(total * share) })).filter((row) => row.count > 0)

/** The report of the whole team, of a project, or of one app with `env`. Null when there is no such app. */
export function reportOf(
  store: Store, whose: { project: string | null; app: string | null; env?: string }, query: (name: string) => string | null, now: Date,
): AnalyticsReport | null {
  const { project: slug, app, env = "production" } = whose
  const period = query("period")
  const projects = store.projects.filter((p) => !slug || p.slug === slug)
  const seen = whose.env
    ? projects.map((p) => visitorsOf(p, env, app, period, now))
    : projects.flatMap((p) => p.services.filter((s) => s.kind === "app" && s.env === env && (!app || s.name === app))
      .map((s) => visitorsOf(p, env, s.name, period, now)))
  if (app && seen.length === 0) return null

  const lists = { page: PAGES, source: SOURCES, country: COUNTRIES, device: DEVICES }
  const chosen = { page: query("page"), source: query("source"), country: query("country"), device: query("device") }
  const named = (name: keyof typeof lists) => (chosen[name] === "unknown" ? "" : chosen[name])
  let share = 1
  for (const name of ["page", "source", "country", "device"] as const) {
    if (chosen[name]) share *= lists[name].find(([label]) => label === named(name))?.[1] ?? 0
  }
  const narrowed = Object.values(chosen).some(Boolean)
  /** All who came from Serbia came from there, but opened every page. */
  const list = (name: keyof typeof lists): [string, number][] => (name !== "page" && chosen[name] ? [[named(name)!, 1]] : lists[name])

  const sum = (of: (one: (typeof seen)[number]) => number) => seen.reduce((total, one) => total + of(one), 0)
  const less = (n: number) => Math.round(n * share)
  const days = (seen.find((one) => one.days.length)?.days ?? []).map(({ date }, i) => ({
    date, visits: less(sum((one) => one.days[i]?.visits ?? 0)), pageviews: less(sum((one) => one.days[i]?.pageviews ?? 0)),
    requests: narrowed ? null : sum((one) => one.days[i]?.requests ?? 0),
  }))
  const before = reportPeriodOf(period) === "12m" || days.length === 0 ? null : days
  const points = days.length * (reportPeriodOf(period) === "24h" ? 3_600_000 : 86_400_000)
  const [requests, failed, robots] = [sum((one) => one.requests), sum((one) => one.failed), sum((one) => one.robots)]
  const [pageviews, visits, visitors] = [less(sum((one) => one.pageviews)), less(sum((one) => one.visits)), less(sum((one) => one.visitors))]
  return {
    note: whose.env ? (seen[0]?.note ?? "") : "", period: reportPeriodOf(period), app: whose.env ? (seen[0]?.app ?? null) : null,
    counted: seen.some((one) => one.counted), online: Math.round(sum((one) => one.visitors) / 400),
    totals: {
      visitors, pageviews, visits, bounceRate: visits ? 38 : 0, averageSeconds: visits ? 96 : 0,
      requests: narrowed ? null : requests, robots: narrowed ? null : robots, failed: narrowed ? null : failed,
      bytes: narrowed ? null : sum((one) => one.bytes), typical: narrowed || !requests ? null : "300",
    },
    change: before
      ? { visitors: 9, pageviews: 12, visits: 8, requests: narrowed ? null : 6, failed: narrowed || !failed ? null : -25 }
      : { visitors: null, pageviews: null, visits: null, requests: null, failed: null },
    days,
    daysBefore: before && before.map((day, i) => ({
      date: new Date(Date.parse(day.date) - points).toISOString().slice(0, 10) + day.date.slice(10),
      visits: Math.round(before.at(-1 - i)!.visits * 0.92), pageviews: Math.round(before.at(-1 - i)!.pageviews * 0.89),
      requests: day.requests === null ? null : Math.round(before.at(-1 - i)!.requests! * 0.94),
    })),
    pages: some(pageviews, list("page")), sources: some(visits, list("source")),
    countries: some(visitors, list("country")), devices: some(visitors, list("device")),
    robots: narrowed ? [] : some(robots, ROBOTS), failedAddresses: narrowed ? [] : some(failed * 4, FAILED),
  }
}

export function reportCsv(report: AnalyticsReport): string {
  const parts = { pages: report.pages, sources: report.sources, countries: report.countries, devices: report.devices, robots: report.robots, failed_addresses: report.failedAddresses }
  return csv([
    ["part", "name", "count"],
    ...(["visitors", "pageviews", "visits", "requests", "robots", "failed"] as const).filter((name) => report.totals[name] !== null)
      .map((name) => ["total", name, String(report.totals[name])]),
    ...report.days.map((day) => ["visits", day.date, String(day.visits)]),
    ...Object.entries(parts).flatMap(([part, rows]) => rows.map((r) => [part, r.label || "unknown", String(r.count)])),
  ])
}
