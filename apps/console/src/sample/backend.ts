import type { AllAnalytics, Analytics, AtCloudflare } from "@/contract/analytics"
import { PERIODS, periodOf } from "@/contract/analytics"
import type { ErrorExplanation, ErrorIssue } from "@/contract/errors"
import type { CardPlace } from "@/contract/map"
import type { Capabilities, PluginManifest, PluginState } from "@/contract/plugins"
import type { AppAdded, AppDetail, Part, ProjectDetail, ProjectSummary, Service, Variables } from "@/contract/projects"
import type { ActivityEvent } from "@/contract/team"
import type { TeamApp } from "@/contract/team-apps"
import type { Usage } from "@/contract/usage"
import { VARIABLE_NAME } from "@/lib/parse-variables"

import { ok, refuse, type Answer } from "./answer"
import { mailReady, panelMail } from "./panel-mail"
import { canCancel, canRollBackTo, isRunning, liveVersions, viewDeployment } from "./deployments"
import { adminBackups, backups } from "./backups"
import { adoptSchedule, databases, forgetDatabase } from "./databases"
import { domains, projectDns, projectDomains } from "./domains"
import { mail, projectMail } from "./mail"
import { cloudflare } from "./addons"
import { repositories } from "./repositories"
import { reseller, storageCard, teamAiKeys, teamBuckets } from "./reseller"
import { schedules, teamChecks, teamJobs, uptimeCard } from "./schedules"
import { MANIFESTS } from "./manifests"
import { liveApps, platform } from "./platform"
import { allProblems, CRASHES, problemsOf } from "./problems"
import { dependentsOf, isOn, isPluginOn, offFor, resolveItems, type Scope } from "./resolve"
import { securityOf } from "./security"
import { SAMPLE_TIMING, type Store, type StoredDeployment, type StoredProject, type StoredService } from "./store"
import { account } from "./account"
import { aiApps } from "./ai-apps"
import { logs, logsCard } from "./logs"
import { forgetPlaces, projectMap, savePlaces } from "./map"
import { newcomers, team } from "./team"
import { install, marketplace } from "./templates"
import { changeVolumes, volumesOf } from "./volumes"
import { teamsUse, usedInProject } from "./usage"
import { given, rememberGiven, rememberRepository, waitingOf } from "./waiting"

const PERSON = { name: "Sam Reed", email: "sam@northlight.example", role: "platform_admin" as const }
const WINDOW_DAYS = 30

/** Settings that belong to one app. They exist only for apps that come from Git. */
const PER_APP = new Set(["git", "build", "health-check"])
const CARD_OWNER: Record<string, string> = {
  visitors: "analytics", uptime: "uptime", errors: "errors", storage: "storage", usage: "usage",
}

const inApp = (project: StoredProject, env: string, app: string | null) =>
  project.deployments.filter((d) => d.env === env && d.app === app)

const viewAll = (project: StoredProject, env: string, app: string | null, now: Date) => {
  const all = inApp(project, env, app)
  return [...all]
    .sort((a, b) => b.startedAt.getTime() - a.startedAt.getTime())
    .map((d) => viewDeployment(d, all, now))
}

/** A team is offered only what the platform has. */
function pluginStates(store: Store, scope: Scope): PluginState[] {
  const offered = (m: PluginManifest) => m.audience === "team" && isOn(m, MANIFESTS, store.offEverywhere)
  return MANIFESTS.filter((m) => !m.core && (scope === "platform" || offered(m))).map((m) => ({
    ...m, enabled: isOn(m, MANIFESTS, offFor(store, scope)), locked: false,
  }))
}

function switchPlugin(store: Store, scope: Scope, key: string, body: { enabled?: boolean; with?: string[] }): Answer {
  const manifest = MANIFESTS.find((m) => m.key === key)
  if (manifest?.core) return refuse(409, "The core can't be switched off.")
  if (!manifest || !pluginStates(store, scope).some((p) => p.key === key)) return refuse(404, "Plugin not found.")
  const label = (k: string) => MANIFESTS.find((m) => m.key === k)?.label ?? k
  const off = offFor(store, scope)
  const choice = scope === "platform" ? store.offEverywhere : store.off
  if (body.enabled) {
    const missing = manifest.requires.filter((k) => !MANIFESTS.some((m) => m.key === k && isOn(m, MANIFESTS, off)))
    if (missing.length) return refuse(409, `${manifest.label} needs ${missing.map(label).join(" and ")}.`)
    choice.delete(key)
  } else {
    const dependents = dependentsOf(key, MANIFESTS, off).map((m) => m.key)
    const unnamed = dependents.filter((k) => !body.with?.includes(k))
    if (unnamed.length) return refuse(409, `${unnamed.map(label).join(" and ")} needs ${manifest.label}.`)
    for (const k of [key, ...dependents]) choice.add(k)
  }
  return ok(pluginStates(store, scope))
}

function pluginSettings(store: Store, method: string, key: string, changes: Record<string, string>): Answer {
  const plugin = pluginStates(store, "team").find((p) => p.key === key)
  if (!plugin) return refuse(404, "Plugin not found.")
  const chosen: Record<string, string> = { ...store.pluginSettings[key] }
  for (const [name, raw] of Object.entries(method === "PATCH" ? changes : {})) {
    const setting = plugin.settings.find((s) => s.key === name)
    if (!setting) return refuse(422, `There is no setting called ${name}.`)
    const { label, kind, choices, least, most } = setting
    const value = raw.trim()
    if (kind === "choice" && !choices.some((c) => c.value === value)) return refuse(422, `${label}: choose one of the options.`)
    if (kind === "number" && (!/^\d{1,9}$/.test(value) || Number(value) < least || Number(value) > most)) {
      return refuse(422, `${label}: enter a whole number from ${least} to ${most}.`)
    }
    if (kind === "time" && !/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) return refuse(422, `${label}: enter a time such as 03:00.`)
    const wrong = kind === "addresses" && value.split(/[\s,;]+/).find((part) => part && !/^([\d.]+|[\da-f:]*:[\da-f:]*)(\/\d+)?$/i.test(part))
    if (wrong) return refuse(422, `${label}: ${wrong} isn't an IP address.`)
    chosen[name] = value
  }
  if (method === "PATCH") store.pluginSettings[key] = chosen
  return ok(Object.fromEntries(plugin.settings.map((s) => [s.key, chosen[s.key] ?? s.default])))
}

function summary(store: Store, project: StoredProject, now: Date): ProjectSummary {
  const since = new Date(now.getTime() - WINDOW_DAYS * 24 * 60 * 60 * 1000)
  const all = inApp(project, "production", project.mainApp)
  // The version that was live when the window opened started before it.
  const before = liveVersions(all.filter((d) => d.startedAt < since), now)[0]
  const services = shownServices(store, project, "production", now)
  const main = services.find((s) => s.kind === "app" && s.name === project.mainApp)
  return {
    slug: project.slug,
    name: project.name,
    address: project.address,
    state: project.services.length === 0 ? "empty" : main?.state === "running" ? (liveVersions(all, now).length ? "live" : "stopped") : (main?.state ?? "stopped"),
    deployments: viewAll(project, "production", project.mainApp, now).filter(
      (d) => new Date(d.createdAt) >= since || d.id === before?.id,
    ),
    mainApp: project.mainApp, busy: main?.busy ?? null, problems: allProblems(services, project.mainApp),
  }
}

/** Where people open an app. */
function opensAt(project: StoredProject, env: string, app: string): string | null {
  if (app === project.mainApp) return project.environments.find((e) => e.slug === env)?.address ?? null
  return `${env === "production" ? "" : `${env}-`}${app}.apps.example`
}

function viewService(project: StoredProject, stored: StoredService, now: Date): Service {
  const { env, wrong, busy = null, stoppedAt, ...service } = stored
  const all = service.kind === "app" ? inApp(project, env, service.name) : []
  const live = liveVersions(all, now)[0]
  const liveSince = live ? viewDeployment(live, all, now).liveAt : null
  if (stoppedAt && liveSince && new Date(liveSince) > stoppedAt) service.state = "running"
  const coming = all.findLast((d) => isRunning(d, now))
  // None of its versions went live yet. When none is on its way either, the backend says that it never ran.
  if (all.length > 0 && !live) Object.assign(service, { state: "stopped", everRan: coming !== undefined })
  const how = { crashing: wrong === CRASHES, problems: problemsOf(project, { ...stored, ...service }, now) }
  if (service.kind === "database") {
    return { ...service, ...how, busy, ref: service.id, address: null, deploying: false, coming: null, liveSince: null }
  }
  return {
    ...service, ...how, ref: service.name, address: service.everRan ? opensAt(project, env, service.name) : null, liveSince,
    deploying: coming !== undefined, busy: coming ? "deploying" : busy,
    coming: coming ? { deployment: coming.id, canCancel: canCancel(coming, now) } : null,
  }
}

/** Made up: an app from Git is one container, any other also has a database, and an imported one a helper that did its work and ended. */
function partsOf(service: Service): Part[] {
  const { state } = service
  if (!service.everRan) return []
  if (service.origin === "git") return [{ name: "app", image: `tetra-${service.name}:9d51c7e20`, state }]
  const parts: Part[] = [{ name: "app", image: `${service.name}:2`, state }, { name: "db", image: "postgres:17", state }]
  return service.origin === "imported" ? [...parts, { name: "migrate", image: "registry.example/web:1", state: "finished" }] : parts
}

function appDetail(project: StoredProject, env: string, name: string, now: Date): Answer {
  if (!project.environments.some((e) => e.slug === env)) return refuse(404, "This environment no longer exists.")
  const stored = project.services.find((s) => s.kind === "app" && s.env === env && s.name === name)
  if (!stored) return refuse(404, "App not found.")
  const service = viewService(project, stored, now)
  const all = inApp(project, env, name)
  const live = liveVersions(all, now)[0]
  return ok({
    service, live: live ? viewDeployment(live, all, now) : null,
    parts: partsOf(service), partsNote: "", waiting: waitingOf(project, env, name, now).waiting,
  } satisfies AppDetail)
}

function detail(store: Store, project: StoredProject, envSlug: string, now: Date): Answer {
  const environment = project.environments.find((e) => e.slug === envSlug)
  if (!environment) return refuse(404, "This environment no longer exists.")
  store.seen = { slug: project.slug, env: envSlug }
  const services = project.services.filter((s) => s.env === envSlug)
  const all = inApp(project, envSlug, project.mainApp)
  const live = liveVersions(all, now)[0]
  const strip = <T extends { slug: string; address: string | null }>({ address, ...rest }: T) => ({
    ...rest,
    id: `${project.slug}:${rest.slug}`,
  })
  return ok({
    slug: project.slug,
    name: project.name,
    environments: project.environments.map(strip),
    environment: strip(environment),
    address: environment.address,
    services: shownServices(store, project, envSlug, now),
    mainApp: services.some((s) => s.kind === "app") ? project.mainApp : null,
    live: live ? viewDeployment(live, all, now) : null,
    keptData: (project.kept ?? []).filter((k) => k.env === envSlug).map(({ env: _, ...k }) => k),
  } satisfies ProjectDetail)
}

const shownServices = (store: Store, project: StoredProject, env: string, now: Date) =>
  project.services
    .filter((s) => s.env === env && (s.kind !== "database" || isPluginOn(store, "databases")))
    .map((s) => viewService(project, s, now))

function mapAnswer(store: Store, project: StoredProject, method: string, env: string, given: { places?: CardPlace[]; others?: CardPlace[] }, now: Date): Answer {
  if (!project.environments.some((e) => e.slug === env)) return refuse(404, "This environment no longer exists.")
  if (method === "GET") return projectMap(store, project, env, shownServices(store, project, env, now))
  return method === "PUT" ? savePlaces(store, project, env, given.places ?? [], given.others ?? []) : forgetPlaces(store, project, env)
}

function start(
  store: Store,
  project: StoredProject,
  env: string,
  app: string,
  what: Pick<StoredDeployment, "kind" | "message" | "branch" | "commit" | "outcome" | "repository">,
  now: Date,
): Answer {
  const service = project.services.find((s) => s.env === env && s.kind === "app" && s.name === app)
  if (!service) return refuse(404, "App not found.")
  if (service.origin !== "git") return refuse(409, "Deploying from Git isn't available for this app.")
  if (inApp(project, env, app).some((d) => isRunning(d, now))) return refuse(409, "A deployment is already running.")
  const deployment: StoredDeployment = {
    id: `d${++store.counter}`, env, app, author: PERSON.name, startedAt: now, cancelledAt: null,
    timing: SAMPLE_TIMING, got: given(project, app), ...what,
  }
  project.deployments.push(deployment)
  return ok(viewDeployment(deployment, inApp(project, env, app), now), 201)
}

function deploy(store: Store, project: StoredProject, body: { env?: string; app?: string; commit?: string }, now: Date) {
  const env = body.env ?? "production"
  const app = body.app ?? project.mainApp ?? ""
  const earlier = inApp(project, env, app)
  const again = body.commit ? earlier.find((d) => d.commit === body.commit) : undefined
  if (body.commit && !again) return refuse(404, "Commit not found.")
  const latest = earlier.at(-1)
  const next = project.next[app]
  // Previews and staging build their own branch again.
  const source = again ?? (env === "production" ? next : latest)
  return start(store, project, env, app, {
    kind: "deployment",
    message: source?.message ?? null,
    branch: again?.branch ?? latest?.branch ?? "main",
    commit: source?.commit ?? "",
    outcome: !again && env === "production" ? (next?.outcome ?? "ready") : "ready",
  }, now)
}

function makeLive(store: Store, project: StoredProject, env: string, now: Date): Answer {
  const version = liveVersions(inApp(project, env, project.mainApp), now)[0]
  if (!version || !project.mainApp || env === "production") return refuse(404, "Nothing to make live.")
  return start(store, project, "production", project.mainApp, {
    kind: "made_live", message: version.message, branch: version.branch, commit: version.commit, outcome: "ready",
  }, now)
}

function deploymentAction(store: Store, project: StoredProject, id: string, action: string, now: Date): Answer {
  const target = project.deployments.find((d) => d.id === id)
  if (!target) return refuse(404, "Deployment not found.")
  const all = inApp(project, target.env, target.app)
  if (action === "cancel") {
    if (!canCancel(target, now)) return refuse(409, "It's too late to cancel this deployment.")
    target.cancelledAt = now
    return ok(viewDeployment(target, all, now))
  }
  if (action === "rollback") {
    if (!canRollBackTo(target, all, now)) return refuse(409, "This version is no longer kept.")
    const { message, branch, commit, repository } = target
    return start(store, project, target.env, target.app, { kind: "rollback", message, branch, commit, repository, outcome: "ready" }, now)
  }
  return refuse(404, "Not found.")
}

function problemWith(section: string, values: Record<string, string>): string | null {
  if (section === "general" && "name" in values && !values.name.trim()) return "Enter a name for the project."
  if (section === "health-check") {
    if (values.path && !values.path.startsWith("/")) return "Start the page address with a slash, such as /health."
    if ("seconds" in values) {
      const seconds = Number(values.seconds)
      if (!Number.isInteger(seconds) || seconds < 1 || seconds > 600) return "Enter a whole number of seconds from 1 to 600."
    }
  }
  return null
}

function settings(project: StoredProject, section: string, app: string, change: Record<string, string> | null): Answer {
  if (section === "general") {
    if (change) {
      const problem = problemWith(section, change)
      if (problem) return refuse(422, problem)
      if (change.name) project.name = change.name.trim()
      if (change.mainApp) project.mainApp = change.mainApp
    }
    return ok({ name: project.name, mainApp: project.mainApp ?? "" })
  }
  const key = PER_APP.has(section) ? `${section}:${app}` : section
  const current = project.settings[key]
  if (!current) return refuse(404, "These settings don't exist for this project.")
  if (section === "git") {
    current.pushUrl ??= current.pushes === "no" ? "" : `https://panel.example/api/v1/webhooks/github/${project.slug}-${app}`
  }
  if (change) {
    const problem = problemWith(section, change)
    if (problem) return refuse(422, problem)
    if (section === "git" && change.repository) rememberRepository(project, app, current.repository)
    Object.assign(current, change)
  }
  return ok(current)
}

/** Whether an event is about the project or something it has. Null when there is no such project. */
function aboutProject(store: Store, slug: string): ((event: ActivityEvent) => boolean) | null {
  const project = store.projects.find((p) => p.slug === slug)
  if (!project) return null
  const itself = `${store.team.slug}/${slug}`
  const apps = project.services.filter((s) => s.kind === "app").map((s) => `${itself}-${s.name}`)
  const databases = project.services.filter((s) => s.kind === "database").map((s) => s.id)
  const hostnames = [project.address, ...store.addresses.filter((a) => a.project === slug).map((a) => a.hostname)]
  return ({ action, target }) => {
    const kind = action.slice(0, action.indexOf("."))
    if (["project", "environment", "uptime"].includes(kind)) return target === itself || target.startsWith(`${itself}/`)
    if (["app", "import", "deploy"].includes(kind)) return apps.includes(target)
    if (kind === "database") return databases.includes(target)
    return kind === "domain" && hostnames.includes(target)
  }
}

function card(store: Store, project: StoredProject, segment: string, env: string, asked: string | null, now: Date): Answer {
  // The core's own, which is never off.
  if (segment === "logs") return ok(logsCard(project.slug, project.mainApp, now))
  const owner = CARD_OWNER[segment]
  if (!owner) return refuse(404, "Not found.")
  if (!isPluginOn(store, owner)) return refuse(404, "plugin_disabled")
  switch (segment) {
    case "visitors": {
      const seen = visitorsOf(project, "production", null, "7d", now)
      return ok({ total: seen.visitors, days: seen.days.map((d) => d.visits), note: seen.note })
    }
    case "uptime":
      return ok(uptimeCard(store, project.slug, now))
    case "errors": {
      const app = asked ?? project.mainApp
      if (asked && !project.services.some((s) => s.kind === "app" && s.env === env && s.name === asked)) return refuse(404, "App not found.")
      if (!app) return ok({ count: 0, note: "Add an app first. Crashes are collected per app.", app: null, dsn: "", issues: [] })
      const issues = app === project.mainApp ? crashesOf(project, now) : []
      return ok({ count: issues.length, note: "", app, dsn: `https://key@errors.example/${project.slug}`, issues })
    }
    case "usage": {
      if (!project.environments.some((e) => e.slug === env)) return refuse(404, "This environment no longer exists.")
      const used = usedInProject(store, project, env, asked)
      return used ? ok(used) : refuse(404, "App not found.")
    }
    default:
      return ok(storageCard(store, project.slug))
  }
}

/** Harbor Cafe has two recent crashes; the other projects none. */
function crashesOf(project: StoredProject, now: Date): ErrorIssue[] {
  if (project.slug !== "harbor-cafe") return []
  const ago = (hours: number) => new Date(now.getTime() - hours * 60 * 60 * 1000).toISOString()
  return [
    { id: "e1", title: "TypeError: Cannot read properties of undefined (reading 'price')", culprit: "app/menu/page.tsx", count: 14, lastSeen: ago(2) },
    { id: "e2", title: "ECONNREFUSED 127.0.0.1:5432", culprit: "lib/db.ts", count: 3, lastSeen: ago(20) },
  ]
}

const EXPLAINED: Record<string, ErrorExplanation> = {
  e1: {
    title: "TypeError: Cannot read properties of undefined (reading 'price')", culprit: "app/menu/page.tsx",
    summary: "The code reads price from something that isn't there, most likely a menu item that was removed or not loaded yet.",
    likelyCauses: ["A menu item without a price", "The data was used before it loaded"],
    suggestedFixes: ["Check that the item exists before reading its price", "Give items a default price"],
    confidence: "medium", source: "heuristic",
  },
  e2: {
    title: "ECONNREFUSED 127.0.0.1:5432", culprit: "lib/db.ts",
    summary: "The app can't reach its database: it asks 127.0.0.1, which inside a container is the app itself.",
    likelyCauses: ["DATABASE_URL points to localhost", "The database was stopped"],
    suggestedFixes: ["Set DATABASE_URL to ${{database.url}} in Variables", "Start the database in Services"],
    confidence: "high", source: "heuristic",
  },
}

/** Made-up but steady visitor counts: the same project and period always show the same. */
function visitorsOf(project: StoredProject, env: string, app: string | null, period: string | null, now: Date): Analytics {
  const chosen = periodOf(period)
  const name = app ?? (env === "production" ? project.mainApp : null) ?? project.services.find((s) => s.env === env && s.kind === "app")?.name ?? null
  const empty = {
    period: chosen, app: name, counted: false, requests: 0, robots: 0, failed: 0, bytes: 0, visitors: 0, pageviews: 0, visits: 0, bounceRate: 0, averageSeconds: 0,
    days: [], topPages: [], topReferrers: [],
  }
  if (!name) return { ...empty, note: "Add an app first. Visitors are counted per app." }
  const { points } = PERIODS.find((p) => p.value === chosen)!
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
function atCloudflare(store: Store, project: StoredProject, env: string, app: string | null, period: string | null, now: Date): AtCloudflare {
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

function allVisitors(store: Store, period: string | null, now: Date): AllAnalytics {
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
  return { period: periodOf(period), requests: sum("requests"), visitors: sum("visitors"), pageviews: sum("pageviews"), projects }
}

function volumes(project: StoredProject, env: string, name: string | null, now: Date): Answer {
  const apps = project.services.filter((s) => s.kind === "app" && s.env === env)
  const app = name ? apps.find((s) => s.name === name) : apps.find((s) => s.name === project.mainApp) ?? apps[0]
  if (name && !app) return refuse(404, "This app isn't in this environment.")
  if (!app) {
    return ok({ app: null, project: null, note: "Add an app first.", canChange: false, fromGit: false, preview: false, mounts: [], volumes: [] })
  }
  return volumesOf(project, app, now)
}

/** Like the real one: a staging environment, empty until an app goes there. */
function addEnvironment(project: StoredProject, typed: string): Answer {
  const name = typed.trim()
  if (!name || name.length > 120) return refuse(422, "Enter a name of at most 120 characters.")
  const slug = slugOf(name) || "staging"
  if (project.environments.some((e) => e.slug === slug)) return refuse(409, `An environment named '${slug}' already exists.`)
  const env = { slug, name, kind: "staging" as const, address: null }
  project.environments.push(env)
  return ok({ id: `${project.slug}:${slug}`, slug, name, kind: env.kind }, 201)
}

/** An empty one, or a preview with its app. Production stays. */
function deleteEnvironment(project: StoredProject, slug: string): Answer {
  const env = project.environments.find((e) => e.slug === slug)
  if (!env) return refuse(404, "This environment no longer exists.")
  if (env.kind === "production") return refuse(409, "Production stays. Delete the project instead.")
  const inside = project.services.filter((s) => s.env === slug)
  if (project.kept?.some((k) => k.env === slug)) {
    return refuse(409, "Delete the kept data of removed apps in this environment first.")
  }
  if (env.kind !== "preview" && inside.length > 0) return refuse(409, "Move the environment's apps before deleting it.")
  project.services = project.services.filter((s) => s.env !== slug)
  project.deployments = project.deployments.filter((d) => d.env !== slug)
  project.environments = project.environments.filter((e) => e.slug !== slug)
  return { status: 204, body: null }
}

const slugOf = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40)

/** A new app from Git, in a project that is there or in one of its own. */
function addApp(store: Store, into: StoredProject | null, body: Record<string, string>, env: string, now: Date): Answer {
  const name = (body.name ?? "").trim()
  if (!name) return refuse(422, "Enter a name of at most 120 characters.")
  if (!/^[^\s/]+\.[^\s/]+[/:]\S+$|^\w+:\/\/\S+$/.test((body.repository ?? "").trim())) {
    return refuse(422, "Enter the address of the repository, such as github.com/acme/shop.")
  }
  if (!/^[^\s-]\S*$/.test(body.branch ?? "")) return refuse(422, "Enter the name of a branch, such as main.")
  const slug = slugOf(name) || "project"
  if (!into && store.projects.some((p) => p.slug === slug)) return refuse(409, `A project named '${slug}' already exists.`)
  const project: StoredProject = into ?? {
    slug, name, address: `${slug}.example`,
    environments: [{ slug: "production", name: "Production", kind: "production", address: `${slug}.example` }],
    services: [], mainApp: null, deployments: [], next: {}, settings: {}, variables: {},
  }
  let app = slug
  for (let n = 2; project.services.some((s) => s.name === app); n++) app = `${slug}-${n}`
  if (!into) store.projects.push(project)
  project.services.push({ id: `${env}-${app}`, kind: "app", name: app, detail: "App from Git", state: "running", origin: "git", everRan: true, env })
  project.mainApp ??= app
  project.settings[`git:${app}`] = { repository: body.repository.trim(), branch: body.branch, pushes: "no" }
  project.settings[`build:${app}`] = { folder: "", build: "", start: "" }
  project.settings[`health-check:${app}`] = { path: "", seconds: "60" }
  const started = start(store, project, env, app, {
    kind: "deployment", message: "First version", branch: body.branch, commit: "4be10d7c2", outcome: "ready",
  }, now)
  return ok({ slug: project.slug, app, deploymentId: (started.body as { id: string }).id } satisfies AppAdded, 201)
}

function variables(project: StoredProject, env: string, app: string, method: string, key: string | undefined, body: unknown, now: Date): Answer {
  const readOnly = project.environments.find((e) => e.slug === env)?.kind === "preview"
  const own = (project.variables[app] ??= [])
  if (method !== "GET" && readOnly) return refuse(409, "A preview uses the variables of its app. Change them there.")
  if (method !== "GET") rememberGiven(project, app)
  if (method === "PUT") {
    const entered = (body as { variables: StoredProject["variables"][string] }).variables
    const bad = entered.find((v) => !VARIABLE_NAME.test(v.key))
    if (bad) return refuse(422, `"${bad.key}" can't be a name. Use letters, digits and _, and don't start with a digit.`)
    const kept = own.filter((v) => !entered.some((e) => e.key === v.key))
    project.variables[app] = [...kept, ...entered].sort((a, b) => (a.key < b.key ? -1 : 1))
  }
  if (method === "DELETE") {
    if (!own.some((v) => v.key === key)) return refuse(404, "Variable not found.")
    project.variables[app] = own.filter((v) => v.key !== key)
  }
  return ok({
    variables: project.variables[app].map(({ key, value, secret }) => ({ key, value: secret ? null : value, secret })),
    readOnly,
    references: readOnly ? [] : project.services
      .filter((s) => s.kind === "database" && s.env === env)
      .map((s) => ({ service: s.name, fields: ["url", "host", "port", "user", "password", "database"] })),
    ...waitingOf(project, env, app, now),
  } satisfies Variables)
}

/** Answers one request the way the real backend will. `path` may carry a query. */
export function handle(store: Store, method: string, path: string, body: unknown, now: Date): Answer {
  const url = new URL(path, "http://sample")
  const parts = url.pathname.split("/").filter(Boolean).map(decodeURIComponent)
  const query = (name: string) => url.searchParams.get(name)
  const data = (body ?? {}) as Record<string, never>
  const at = (pattern: string) => {
    const wanted = `${method} ${parts.join("/")}`.split("/")
    const given = pattern.split("/")
    return wanted.length === given.length && given.every((g, i) => g === "*" || g === wanted[i])
  }

  const mailed = panelMail(store, method, parts, data, now)
  if (mailed) return mailed
  const joined = newcomers(store.team, method, parts, query, data)
  if (joined) return joined
  const me = store.team.members.find((m) => m.email === PERSON.email)
  if (me) me.ai_apps = store.aiApps.length
  if (me && at(`DELETE team/members/${me.id}/ai-apps`)) store.aiApps = []
  const teams = team(store.team, method, parts, query, data, (slug) => aboutProject(store, slug))
  // The panel mails an invitation too, when its email is set up.
  if (teams) return at("POST team/invites") && teams.status < 400 ? ok({ ...(teams.body as object), emailed: mailReady(store) }) : teams
  const own = account(store.account, method, parts, data, () => ++store.counter)
  if (own) return own
  const keys = repositories(store.deployKeys, method, parts, query("repository"), data, now, () => ++store.counter)
  if (keys) return keys
  const usageOn = MANIFESTS.some((m) => m.key === "usage" && isOn(m, MANIFESTS, store.offEverywhere))
  if (parts[0] === "admin" && parts[1] === "backups") {
    if (store.offEverywhere.has("backups")) return refuse(404, "plugin_disabled")
    return adminBackups(store, method, parts.slice(2), data, now)
  }
  const forStaff = platform(store, method, parts, query, data, now, usageOn, () => store.projects.map((p) => summary(store, p, now)))
  if (forStaff) return forStaff
  if (parts[0] === "console" && parts[1] === "ai-apps") {
    return isPluginOn(store, "mcp") ? aiApps(store, method, parts, query, data, now) : refuse(404, "plugin_disabled")
  }
  if (at("GET account/monitors")) return isPluginOn(store, "uptime") ? ok(teamChecks(store)) : refuse(404, "plugin_disabled")
  if (at("GET jobs")) return isPluginOn(store, "cron") ? ok(teamJobs(store)) : refuse(404, "plugin_disabled")
  if (at("GET storage/buckets")) return isPluginOn(store, "storage") ? ok(teamBuckets(store)) : refuse(404, "plugin_disabled")
  if (at("GET ai/keys")) return isPluginOn(store, "ai") ? ok(teamAiKeys(store)) : refuse(404, "plugin_disabled")
  if (parts[0] === "cloudflare") return isPluginOn(store, "addons") ? cloudflare(store, method, parts, data) : refuse(404, "plugin_disabled")
  if (at("GET meta/capabilities")) {
    return ok({
      team: { slug: store.team.slug, name: store.team.name, status: "active" },
      person: { ...PERSON, name: store.account.name, email: store.account.email, photo: store.account.photo },
      plugins: [
        ...pluginStates(store, "team"),
        ...pluginStates(store, "platform").filter((p) => p.audience === "platform_admin"),
      ].filter((p) => p.enabled).map((p) => p.key),
      items: resolveItems(MANIFESTS, offFor(store, "team"), PERSON.role, store.offEverywhere),
    } satisfies Capabilities)
  }
  if (at("GET plugins")) return ok(pluginStates(store, "team"))
  if (at("GET usage")) {
    if (!isPluginOn(store, "usage")) return refuse(404, "plugin_disabled")
    const apps = liveApps(store)
    const plan_key = store.platform.teams.find((t) => t.slug === store.team.slug)?.plan_key ?? ""
    const plan = store.platform.plans.find((p) => p.key === plan_key)
    return ok({
      plan_key, plan_name: plan?.name ?? "", apps_used: apps, apps_limit: plan?.max_apps ?? 1,
      cpu_millicores_used: apps * 375, cpu_millicores_limit: 4000, mem_mb_used: apps * 307, mem_mb_limit: 4096,
      disk_mb_used: apps * 2560, disk_mb_limit: 25600, domains_used: 3, domains_limit: 0,
      mailboxes_used: 4, mailboxes_limit: 25, mail_storage_mb_used: 3200, mail_storage_mb_limit: 25600,
      enforced: ["apps"],
    } satisfies Usage)
  }
  if (at("GET teams/*/apps")) return parts[1] === store.team.slug ? ok(teamApps(store)) : refuse(404, "Team not found.")
  if (at("GET plugins/*/settings") || at("PATCH plugins/*/settings")) return pluginSettings(store, method, parts[1], data)
  if (at("PUT plugins/*")) return switchPlugin(store, "team", parts[1], data)
  if (at("GET admin/plugins")) return ok(pluginStates(store, "platform"))
  if (at("PUT admin/plugins/*")) return switchPlugin(store, "platform", parts[2], data)
  if (parts[0] === "domains" || parts[0] === "dns") {
    return domains(store, method, parts, query, data, now)
  }
  if (parts[0] === "mail") {
    return mail(store, method, parts, query, data, now)
  }
  if (at("POST apps/*/*") && ["start", "stop", "restart"].includes(parts[2])) return appAction(store, parts[1], parts[2], now)
  if (["POST apps/*/volumes", "PATCH apps/*/volumes/*", "DELETE apps/*/volumes/*"].some(at)) {
    return changeVolumes(store, method, parts, query, data, now)
  }
  if (parts[0] === "marketplace" || (parts[0] === "apps" && parts[1] === "install")) {
    if (!isPluginOn(store, "templates")) return refuse(404, "plugin_disabled")
    return parts[0] === "marketplace" ? marketplace(method, parts) : install(store, method, parts, data)
  }
  if (parts[0] === "backups") {
    if (!isPluginOn(store, "backups")) return refuse(404, "plugin_disabled")
    return backups(store, method, parts, query, data, now)
  }
  if (parts[0] === "databases") {
    if (!isPluginOn(store, "databases")) return refuse(404, "plugin_disabled")
    return databases(store, method, parts, query, data, now)
  }
  if (at("GET console/usage")) {
    if (!isPluginOn(store, "usage")) return refuse(404, "plugin_disabled")
    return ok(teamsUse(store, store.team.slug, query("period"), now))
  }
  if (at("GET console/analytics")) {
    if (!isPluginOn(store, "analytics")) return refuse(404, "plugin_disabled")
    return ok(allVisitors(store, query("period"), now))
  }
  if (at("GET console/projects")) return ok(store.projects.map((p) => summary(store, p, now)))

  if (at("POST console/projects")) return addApp(store, null, data, "production", now)

  if (parts[0] !== "console" || parts[1] !== "projects") return refuse(404, "Not found.")
  const project = store.projects.find((p) => p.slug === parts[2])
  if (!project) return refuse(404, "Project not found.")

  if (at("GET console/projects/*")) return detail(store, project, query("env") ?? "production", now)
  if (at("DELETE console/projects/*")) {
    const left = [
      ...project.services.filter((s) => s.env === "production" && viewService(project, s, now).everRan).map((s) => s.name),
      ...(project.kept ?? []).map((k) => `${k.name} (its kept data)`),
    ]
    if (left.length) return refuse(409, "Remove everything in this project first.", { left })
    store.projects = store.projects.filter((p) => p !== project)
    // Its cron jobs, uptime checks, buckets and keys stay, in no project, as in the backend.
    for (const kept of [...store.cronJobs, ...store.uptimeChecks, ...store.buckets, ...store.aiKeys]) {
      if (kept.project === project.slug) kept.project = null
    }
    return ok(null, 204)
  }
  if (["GET console/projects/*/map", "PUT console/projects/*/map/places", "DELETE console/projects/*/map/places"].some(at)) {
    return mapAnswer(store, project, method, query("env") ?? "production", data, now)
  }
  if (at("GET console/projects/*/deployments")) {
    return ok(viewAll(project, query("env") ?? "production", query("app") ?? project.mainApp, now))
  }
  if (at("GET console/projects/*/deployments/*")) {
    const found = project.deployments.find((d) => d.id === parts[4])
    return found ? ok(viewDeployment(found, inApp(project, found.env, found.app), now)) : refuse(404, "Deployment not found.")
  }
  if (at("POST console/projects/*/deployments/*/*")) return deploymentAction(store, project, parts[4], parts[5], now)
  if (at("POST console/projects/*/deploy")) return deploy(store, project, data, now)
  if (at("POST console/projects/*/make-live")) return makeLive(store, project, String(data.env ?? ""), now)
  if (at("POST console/projects/*/settings/git/pushes") || at("DELETE console/projects/*/settings/git/pushes")) {
    const app = query("app") ?? project.mainApp ?? ""
    const git = project.settings[`git:${app}`]
    if (!git) return refuse(404, "Only an app from Git can be deployed on a push.")
    if ((query("env") ?? "production") !== "production" && project.environments.find((e) => e.slug === query("env"))?.kind === "preview") {
      return refuse(409, "A preview follows its app. Change this in the app it was made from.")
    }
    if (method === "DELETE") {
      Object.assign(git, { pushes: "no", pushUrl: "" })
      return settings(project, "git", app, null)
    }
    const id = crypto.randomUUID()
    Object.assign(git, { pushes: data.previews === false ? "yes" : "previews", pushUrl: `https://panel.example/api/v1/webhooks/github/${id}` })
    return ok({ url: git.pushUrl, secret: (crypto.randomUUID() + crypto.randomUUID()).replaceAll("-", "").slice(0, 40), pushes: git.pushes }, 201)
  }
  if (at("GET console/projects/*/settings/*") || at("PATCH console/projects/*/settings/*")) {
    return settings(project, parts[4], query("app") ?? project.mainApp ?? "", method === "PATCH" ? data : null)
  }
  if (at("GET console/projects/*/apps/*")) return appDetail(project, query("env") ?? "production", parts[4], now)
  if (at("DELETE console/projects/*/services/*")) return removeService(store, project, parts[4], query, now)
  if (at("DELETE console/projects/*/kept-data/*")) {
    const row = project.kept?.find((k) => k.id === parts[4])
    if (!row) return refuse(404, "Kept data not found.")
    if ((query("confirm") ?? "").trim() !== row.name) return refuse(422, "Type the name of the app to delete its data.")
    project.kept = project.kept?.filter((k) => k !== row)
    return ok(null, 204)
  }
  if (at("POST console/projects/*/services/*/move")) return moveService(store, project, parts[4], query, data, now)
  if (at("GET console/projects/*/volumes")) return volumes(project, query("env") ?? "production", query("app"), now)
  if (at("POST console/projects/*/environments")) return addEnvironment(project, String(data.name ?? ""))
  if (at("DELETE console/projects/*/environments/*")) return deleteEnvironment(project, parts[4])
  if (at("POST console/projects/*/apps")) return addApp(store, project, data, query("env") ?? "production", now)
  if (parts[3] === "mail") {
    const answer = projectMail(store, project, method, parts.slice(4))
    if (answer) return answer
  }
  if (parts[3] === "dns") {
    const answer = projectDns(store, project, method, parts.slice(4), query("domain"))
    if (answer) return answer
  }
  if (at("GET console/projects/*/security")) {
    if (!isPluginOn(store, "security")) return refuse(404, "plugin_disabled")
    return ok(securityOf(project, store.account.email, store.account.twoFactor === "on"))
  }
  if (at("GET console/projects/*/logs")) return logs(project.slug, query("app") ?? project.mainApp ?? "", now, query("lines"), query("period"))
  if (["GET console/projects/*/variables", "PUT console/projects/*/variables", "DELETE console/projects/*/variables/*"].some(at)) {
    return variables(project, query("env") ?? "production", query("app") ?? project.mainApp ?? "", method, parts[4], body, now)
  }
  if (at("GET console/projects/*/domains") || at("POST console/projects/*/domains")) {
    return projectDomains(store, project, method, query("env") ?? "production", query("app"), data)
  }
  const scheduled = schedules(store, project.slug, method, parts, data, (key) => isPluginOn(store, key))
  if (scheduled) return scheduled
  const resold = reseller(store, project.slug, method, parts, data, query, (key) => isPluginOn(store, key))
  if (resold) return resold
  if (at("GET console/projects/*/cards/*")) return card(store, project, parts[4], query("env") ?? "production", query("app"), now)
  if (at("GET console/projects/*/errors/*/explain")) {
    if (!isPluginOn(store, "errors")) return refuse(404, "plugin_disabled")
    const issue = crashesOf(project, now).find((i) => i.id === parts[4])
    return issue ? ok(EXPLAINED[issue.id]) : refuse(404, "That crash isn't among the recent ones.")
  }
  if (at("GET console/projects/*/analytics")) {
    if (!isPluginOn(store, "analytics")) return refuse(404, "plugin_disabled")
    return ok(visitorsOf(project, query("env") ?? "production", query("app"), query("period"), now))
  }
  if (at("GET console/projects/*/analytics/cloudflare")) {
    if (!isPluginOn(store, "analytics")) return refuse(404, "plugin_disabled")
    return ok(atCloudflare(store, project, query("env") ?? "production", query("app"), query("period"), now))
  }
  return refuse(404, "Not found.")
}

/** Typed name first. A database takes its backups along; an app its previews. */
function removeService(store: Store, project: StoredProject, id: string, query: (name: string) => string | null, now: Date): Answer {
  const env = query("env") ?? "production"
  const service = project.services.find((s) => s.id === id && s.env === env)
  if (!service) return refuse(404, "Service not found.")
  if ((query("confirm") ?? "").trim() !== service.name) return refuse(422, "Type the name of the service to remove it.")
  if (service.kind === "database") {
    forgetDatabase(store, id)
    return ok(null, 204)
  }
  // An app from Git leaves only what is in its volumes.
  const holds = service.origin !== "git" || project.volumes?.[id]?.some((v) => v.holds)
  if (project.volumes) delete project.volumes[id]
  if (holds && query("data") !== "true") {
    project.kept = [...(project.kept ?? []), { id: `kept-${id}`, name: service.name, removedAt: now.toISOString(), env }]
  }
  const goes = (name: string, at: string) => name === service.name && (at === env || isPreview(project, at))
  project.services = project.services.filter((s) => !(s.kind === "app" && goes(s.name, s.env)))
  project.deployments = project.deployments.filter((d) => !goes(d.app, d.env))
  if (project.mainApp === service.name && env === "production") {
    project.mainApp = project.services.find((s) => s.kind === "app" && s.env === "production")?.name ?? null
  }
  return ok(null, 204)
}

const isPreview = (project: StoredProject, env: string) => project.environments.find((e) => e.slug === env)?.kind === "preview"

function appAction(store: Store, name: string, action: string, now: Date): Answer {
  const here = store.projects
    .flatMap((project) => project.services.map((service) => ({ project, service })))
    .filter(({ service }) => service.kind === "app" && service.name === name)
  const found = here.find((h) => h.project.slug === store.seen?.slug && h.service.env === store.seen.env) ?? here[0]
  if (!found) return refuse(404, "App not found.")
  const { service } = found
  const { busy } = viewService(found.project, service, now)
  if (busy) return refuse(409, `${name} is being ${busy === "restoring" ? "restored" : "deployed"}. Try again when that is done.`)
  if (action === "stop") Object.assign(service, { state: "stopped", stoppedAt: now, wrong: undefined })
  // What keeps crashing does so again.
  else if (service.wrong !== CRASHES) Object.assign(service, { state: "running", stoppedAt: undefined, wrong: undefined })
  const past = { start: "started", stop: "stopped", restart: "restarted" }[action]
  return ok({ ok: true, message: `App ${past}.`, project: name, domain: "" })
}

/** Refused while a variable refers to it with `${{…}}`: such a reference only works inside one environment. */
function moveService(
  store: Store, project: StoredProject, id: string, query: (name: string) => string | null, data: Record<string, unknown>, now: Date,
): Answer {
  const env = query("env") ?? "production"
  const service = project.services.find((s) => s.id === id && s.env === env)
  if (!service || (service.kind === "database" && !isPluginOn(store, "databases"))) return refuse(404, "Service not found.")
  const [slug, toEnv] = String(data.environment ?? "").split(":")
  const target = store.projects.find((p) => p.slug === slug)
  const environment = target?.environments.find((e) => e.slug === toEnv)
  if (!target || !environment) return refuse(404, "Environment not found.")
  if (environment.kind === "preview") return refuse(422, "A service can't be moved into a preview.")
  const apps = project.services.filter((s) => s.kind === "app" && s.env === env).map((s) => s.name)
  const blocking = apps.flatMap((app) =>
    (project.variables[app] ?? [])
      .filter((v) => (service.kind === "app" ? app === service.name && v.value.includes("${{") : v.value.includes(`\${{${service.name}.`)))
      .map((v) => `${app} ${v.key}`),
  )
  if (blocking.length > 0) {
    return refuse(409, "Change these variables first: they only work inside one environment.", { variables: blocking })
  }
  project.services = project.services.filter((s) => s !== service)
  if (service.kind === "app") {
    if (project.mainApp === service.name) project.mainApp = project.services.find((s) => s.kind === "app" && s.env === "production")?.name ?? null
    const versions = inApp(project, env, service.name)
    project.deployments = project.deployments.filter((d) => !versions.includes(d))
    // On a real server two apps never have the same name. Here one of them has no versions then.
    const alone = !target.services.some((s) => s.kind === "app" && s.env === toEnv && s.name === service.name)
    if (alone) target.deployments.push(...versions.map((d) => ({ ...d, env: toEnv })))
    if (target !== project) {
      target.variables[service.name] = project.variables[service.name] ?? []
      delete project.variables[service.name]
    }
    service.id = toEnv === "production" ? service.name : `${toEnv}-${service.name}`
    target.mainApp ??= service.name
  } else {
    const db = store.databases.find((d) => d.id === service.id)
    if (db) {
      Object.assign(db, { project: target.slug, env: toEnv })
      adoptSchedule(store, db)
    }
  }
  service.env = toEnv
  target.services.push(service)
  return ok(viewService(target, service, now))
}

/** Every service of the team, with its project and environment. */
function teamApps(store: Store): TeamApp[] {
  return store.projects.flatMap((project) =>
    project.services
      .filter((s) => s.kind === "app" || isPluginOn(store, "databases"))
      .map((s) => {
        const environment = project.environments.find((e) => e.slug === s.env)!
        return {
          id: `${project.slug}:${s.id}`, name: s.name, kind: s.kind, external_id: s.kind === "database" ? `db-${s.name}` : s.name,
          database_id: s.kind === "database" ? s.id : null,
          project: { id: project.slug, slug: project.slug, name: project.name },
          environment: { id: `${project.slug}:${environment.slug}`, slug: environment.slug, name: environment.name, kind: environment.kind },
        }
      }),
  )
}

