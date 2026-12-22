import type { CronJob, CronRun, TeamCheck, TeamJob, UptimeCard, UptimeCheck } from "@/contract/projects"

import { ok, refuse, type Answer } from "./answer"
import type { SampleAccount } from "./account"

/** The team's, as in the backend. `project` is null for one made before projects had them. */
export type SampleJob = CronJob & { project: string | null; runs: CronRun[] }
export type SampleCheck = UptimeCheck & { project: string | null }
export type SampleSchedules = { cronJobs: SampleJob[]; uptimeChecks: SampleCheck[] }

const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR
const CARD_DAYS = 30
const FIELD = /^(\*|\d+(-\d+)?)(\/\d+)?(,(\*|\d+(-\d+)?)(\/\d+)?)*$/
const METHODS = ["GET", "POST", "HEAD"]

export function sampleSchedules(now: Date): SampleSchedules {
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString()
  const runs = (count: number, every: number, failed: number[] = []): CronRun[] =>
    Array.from({ length: count }, (_, n) => ({
      ok: !failed.includes(n),
      detail: failed.includes(n) ? "Answered 500" : "Answered 200",
      durationMs: 180 + ((n * 37) % 400),
      at: ago(every * (n + 0.25)),
    }))
  const job = (id: string, project: string | null, name: string, schedule: string, url: string, method: CronJob["method"], history: CronRun[]): SampleJob => ({
    id, project, name, schedule, url, method, enabled: true,
    lastRun: history[0]?.at ?? null, ok: history[0]?.ok ?? true, detail: history[0]?.detail ?? "", runs: history,
  })
  const check = (id: string, project: string | null, name: string, url: string, changes: UptimeCheck["changes"]): SampleCheck => ({
    id, project, name, url, enabled: true, status: changes[0]?.status ?? "unknown",
    checkedAt: ago(2 * MINUTE), latencyMs: changes[0]?.status === "down" ? 0 : 140,
    detail: changes[0]?.status === "down" ? "Couldn't connect" : "Answered 200", changes,
  })
  return {
    cronJobs: [
      job("job-reminders", "harbor-cafe", "Send table reminders", "0 10 * * *", "https://harbor-cafe.example/tasks/reminders", "POST", runs(6, DAY)),
      job("job-bookings", "harbor-cafe", "Clear old bookings", "0 4 * * 1", "https://harbor-cafe.example/tasks/clear-bookings", "GET", runs(4, 7 * DAY, [0])),
      job("job-sitemap", null, "Rebuild the sitemap", "30 2 * * *", "https://atlas-docs.example/tasks/sitemap", "POST", runs(3, DAY)),
    ],
    uptimeChecks: [
      check("check-harbor", "harbor-cafe", "harbor-cafe.example", "https://harbor-cafe.example", [
        { status: "up", at: ago(3 * DAY - 6 * MINUTE) },
        { status: "down", at: ago(3 * DAY) },
        { status: "up", at: ago(12 * DAY) },
      ]),
      check("check-booking", "harbor-cafe", "Booking page", "https://harbor-cafe.example/book", [{ status: "up", at: ago(12 * DAY) }]),
      check("check-atlas", "atlas-docs", "atlas-docs.example", "https://atlas-docs.example", [{ status: "up", at: ago(20 * DAY) }]),
      check("check-shop", null, "Old shop", "https://shop.northlight.example", [
        { status: "down", at: ago(5 * HOUR) },
        { status: "up", at: ago(40 * DAY) },
      ]),
    ],
  }
}

const isSchedule = (text: string) => {
  const parts = text.trim().split(/\s+/)
  return parts.length === 5 && parts.every((part) => FIELD.test(part))
}
const isAddress = (text: string) => /^https?:\/\/\S+$/.test(text.trim()) && text.trim().length <= 2048

const viewJob = ({ project: _project, runs: _runs, ...job }: SampleJob): CronJob => job
const viewCheck = ({ project: _project, ...check }: SampleCheck): UptimeCheck => check

const wantsAlerts = (events: string) => ["", "*"].includes(events.trim()) || events.split(",").map((e) => e.trim()).includes("app.down")

/** `GET /account/monitors` and `GET /jobs`, as much of them as the console reads. */
export const teamChecks = (store: SampleSchedules): TeamCheck[] =>
  store.uptimeChecks.map(({ id, name, url, status, project }) => ({ id, name, url, status, project: project ?? "" }))
export const teamJobs = (store: SampleSchedules): TeamJob[] =>
  store.cronJobs.map(({ id, name, schedule, url, method, project }) => ({ id, name, cron: schedule, url, method, project: project ?? "" }))

export function uptimeCard(store: SampleSchedules, project: string, now: Date): UptimeCard {
  const mine = store.uptimeChecks.filter((c) => c.project === project)
  const changes = mine.flatMap((c) => c.changes)
  const from = now.getTime() - CARD_DAYS * DAY
  const since = changes.map((c) => c.at).sort()[0] ?? null
  return {
    checks: mine.filter((c) => c.enabled).map(({ name, status }) => ({ name, status })),
    outages: changes.filter((c) => c.status === "down" && new Date(c.at).getTime() >= from).length,
    since,
  }
}

/** `console/projects/{slug}/uptime…` and `…/cron-jobs…`, or null for any other address. */
export function schedules(
  store: SampleSchedules & { account: SampleAccount; counter: number },
  project: string,
  method: string,
  parts: string[],
  data: Record<string, unknown>,
  isOn: (plugin: string) => boolean,
): Answer | null {
  const [segment, id, action] = parts.slice(3)
  if (segment === "uptime") {
    if (!isOn("uptime")) return refuse(404, "plugin_disabled")
    return uptime(store, project, method, id, action, data)
  }
  if (segment === "cron-jobs") {
    if (!isOn("cron")) return refuse(404, "plugin_disabled")
    return cron(store, project, method, id, action, data)
  }
  return null
}

function uptime(
  store: SampleSchedules & { account: SampleAccount; counter: number },
  project: string, method: string, id: string | undefined, action: string | undefined,
  data: Record<string, unknown>,
): Answer {
  if (!id && method === "GET") {
    return ok({
      checks: store.uptimeChecks.filter((c) => c.project === project).map(viewCheck),
      unlinked: store.uptimeChecks.filter((c) => c.project === null).map(viewCheck),
      alertsTo: store.account.webhooks.filter((w) => w.enabled && wantsAlerts(w.events)).map((w) => w.name),
    })
  }
  if (!id && method === "POST") {
    const url = String(data.url ?? "").trim()
    if (!isAddress(url)) return refuse(422, "The address must start with https:// or http://.")
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, 120) || url.split("://")[1].split("/")[0]
    const added: SampleCheck = {
      // As in the backend, it is checked within the minute.
      id: `check-${++store.counter}`, project, name, url, enabled: true, status: "unknown",
      checkedAt: null, latencyMs: 0, detail: "", changes: [],
    }
    store.uptimeChecks.push(added)
    return ok(viewCheck(added), 201)
  }
  const found = store.uptimeChecks.find((c) => c.id === id)
  if (!found) return refuse(404, "Check not found.")
  if (action === "move" && method === "POST") {
    if (found.project !== null && found.project !== project) return refuse(409, "This check belongs to another project.")
    found.project = project
    return ok(viewCheck(found))
  }
  if (found.project !== project) return refuse(404, "Check not found.")
  if (method === "PATCH") {
    found.enabled = Boolean(data.enabled)
    return ok(viewCheck(found))
  }
  if (method === "DELETE") {
    store.uptimeChecks = store.uptimeChecks.filter((c) => c !== found)
    return ok(null, 204)
  }
  return refuse(404, "Not found.")
}

function cron(
  store: SampleSchedules & { counter: number },
  project: string, method: string, id: string | undefined, action: string | undefined,
  data: Record<string, unknown>,
): Answer {
  if (!id && method === "GET") {
    return ok({
      jobs: store.cronJobs.filter((j) => j.project === project).map(viewJob),
      unlinked: store.cronJobs.filter((j) => j.project === null).map(viewJob),
    })
  }
  const refusal = (schedule: unknown, url: unknown, verb: unknown) => {
    if (schedule !== undefined && schedule !== null && !isSchedule(String(schedule))) {
      return refuse(422, "Write the schedule as five parts: minute, hour, day, month and weekday.")
    }
    if (url !== undefined && url !== null && !isAddress(String(url))) return refuse(422, "The address must start with https:// or http://.")
    if (verb !== undefined && verb !== null && !METHODS.includes(String(verb).toUpperCase())) return refuse(422, "Send it as GET, POST or HEAD.")
    return null
  }
  if (!id && method === "POST") {
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ")
    if (!name) return refuse(422, "Give the job a name.")
    const wrong = refusal(data.schedule ?? "", data.url ?? "", data.method ?? "GET")
    if (wrong) return wrong
    const added: SampleJob = {
      id: `job-${++store.counter}`, project, name: name.slice(0, 120), schedule: String(data.schedule).trim(),
      url: String(data.url).trim(), method: String(data.method ?? "GET").toUpperCase() as CronJob["method"],
      enabled: true, lastRun: null, ok: true, detail: "", runs: [],
    }
    store.cronJobs.push(added)
    return ok(viewJob(added), 201)
  }
  const found = store.cronJobs.find((j) => j.id === id)
  if (!found) return refuse(404, "Job not found.")
  if (action === "move" && method === "POST") {
    if (found.project !== null && found.project !== project) return refuse(409, "This job belongs to another project.")
    found.project = project
    return ok(viewJob(found))
  }
  if (found.project !== project) return refuse(404, "Job not found.")
  if (action === "runs" && method === "GET") return ok(found.runs.slice(0, 10))
  if (!action && method === "PATCH") {
    const wrong = refusal(data.schedule, data.url, data.method)
    if (wrong) return wrong
    if (typeof data.schedule === "string") found.schedule = data.schedule.trim()
    if (typeof data.url === "string") found.url = data.url.trim()
    if (typeof data.method === "string") found.method = data.method.toUpperCase() as CronJob["method"]
    if (typeof data.enabled === "boolean") found.enabled = data.enabled
    return ok(viewJob(found))
  }
  if (!action && method === "DELETE") {
    store.cronJobs = store.cronJobs.filter((j) => j !== found)
    return ok(null, 204)
  }
  return refuse(404, "Not found.")
}
