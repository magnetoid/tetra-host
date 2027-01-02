import { PERIODS, periodOf, type AnalyticsPeriod } from "@/contract/analytics"
import type { Attack, Attacks, AttackSummary, AttackTarget, AttackWatch, FromAddress, WatchState } from "@/contract/attacks"

import { ok, refuse, type Answer } from "./answer"

type Asked = FromAddress["attacks"][number]["asked"]
type StoredAttack = Omit<Attack, "target" | "at" | "beganAt"> & { target: Omit<AttackTarget, "attacks">; at: Date; asked: Asked }
export type SampleAttacks = { wanted: boolean; since: Date; stopped: boolean; list: StoredAttack[] }

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR
const PAGE = 50
/** How long the sample's engine takes to start. */
const STARTS = 5_000

const KINDS: [tried: string, asked: [string, string, string][]][] = [
  ["Looking for holes", [["GET", "/.env", "404"], ["GET", "/config.json", "404"], ["GET", "/backup.zip", "404"], ["GET", "/phpinfo.php", "404"]]],
  ["Looking for WordPress", [["GET", "/wp-login.php", "404"], ["GET", "/wp-includes/wlwmanifest.xml", "404"]]],
  ["Guessing passwords", [["POST", "/login", "401"]]],
  ["Looking for secret files", [["GET", "/.git/config", "404"], ["GET", "/.aws/credentials", "404"]]],
  ["Trying known holes", [["GET", "/cgi-bin/.%2e/.%2e/bin/sh", "400"]]],
]
/** Addresses that are only for documentation. */
const FROM: [address: string, country: string][] = [
  ["203.0.113.24", "NL"], ["198.51.100.7", "US"], ["203.0.113.180", "SG"], ["192.0.2.61", "DE"], ["2001:db8:4::9", "FR"], ["198.51.100.213", ""],
]

export function sampleAttacks(now: Date): SampleAttacks {
  const aimed = (project: string, projectName: string, app: string, host: string, account = "Northlight Studio") => ({ project, projectName, app, host, account })
  const targets = [
    aimed("harbor-cafe", "Harbor Cafe", "web", "harbor-cafe.example"), aimed("atlas-docs", "Atlas Docs", "web", "atlas-docs.example"),
    aimed("harbor-cafe", "Harbor Cafe", "web", "harbor-cafe.example"), aimed("", "Tide Shop", "shop", "tideshop.example", "Tide & Co"),
    aimed("atlas-docs", "Atlas Docs", "api", "api.apps.example"),
  ]
  const list = Array.from({ length: 130 }, (_, i): StoredAttack => {
    const [tried, asked] = KINDS[(i * 7 + (i >> 2)) % KINDS.length]
    const [address, country] = FROM[(i * 5 + (i >> 3)) % FROM.length]
    return {
      id: 1000 - i, address, country, tried, target: targets[(i * 3 + (i >> 1)) % targets.length], requests: 4 + ((i * 13) % 37),
      // Closer together now than a while ago.
      at: new Date(now.getTime() - 20 * MINUTE - (i + (i * i) / 14) * 31 * MINUTE),
      asked: asked.map(([method, path, status]) => ({ method, path, status })),
    }
  })
  return { wanted: true, since: new Date(now.getTime() - 30 * DAY), stopped: false, list }
}

const stateOf = (sample: SampleAttacks, now: Date): WatchState =>
  !sample.wanted ? "off" : sample.stopped ? "stopped" : now.getTime() - sample.since.getTime() < STARTS ? "starting" : "watching"

const seenAt = (sample: SampleAttacks, now: Date) => {
  const state = stateOf(sample, now)
  if (state === "off" || state === "starting") return null
  return new Date(now.getTime() - (state === "stopped" ? 3 * HOUR : 20_000)).toISOString()
}

/** The hours or days of a period, the running one included. */
function spanOf(period: AnalyticsPeriod, now: Date) {
  const unit = period === "24h" ? HOUR : DAY
  const count = PERIODS.find((p) => p.value === period)!.points
  const first = Math.floor(now.getTime() / unit) - count + 1
  return { unit, count, first, begins: first * unit }
}

const mostFirst = <T extends { attacks: number }>(list: Iterable<T>) => [...list].sort((a, b) => b.attacks - a.attacks)

function summaryOf(sample: SampleAttacks, rawPeriod: string | null, project: string | null, now: Date): AttackSummary {
  const period = periodOf(rawPeriod)
  const { unit, count, first, begins } = spanOf(period, now)
  const list = sample.list.filter((a) => a.at.getTime() >= begins && (!project || a.target.project === project))
  const by = Array.from({ length: count }, () => 0)
  const targets = new Map<string, AttackTarget>()
  const tried = new Map<string, { label: string; attacks: number }>()
  const byProject: AttackSummary["byProject"] = {}
  for (const attack of list) {
    const place = Math.floor(attack.at.getTime() / unit) - first
    by[place] += 1
    const target = targets.get(attack.target.host) ?? { ...attack.target, attacks: 0 }
    targets.set(target.host, { ...target, attacks: target.attacks + 1 })
    tried.set(attack.tried, { label: attack.tried, attacks: (tried.get(attack.tried)?.attacks ?? 0) + 1 })
    if (!project && target.project) {
      const own = (byProject[target.project] ??= { attacks: 0, by: by.map(() => 0) })
      own.attacks += 1
      own.by[place] += 1
    }
  }
  return {
    watch: { state: stateOf(sample, now), seenAt: seenAt(sample, now) }, period, wholeServer: !project,
    ever: sample.list.some((a) => !project || a.target.project === project),
    attacks: list.length, addresses: new Set(list.map((a) => a.address)).size, apps: targets.size,
    points: by.map((attacks, i) => {
      const date = new Date((first + i) * unit).toISOString()
      return { date: unit === HOUR ? `${date.slice(0, 13)}:00:00Z` : date.slice(0, 10), attacks }
    }),
    targets: mostFirst(targets.values()), tried: mostFirst(tried.values()), byProject,
  }
}

const shown = ({ at, asked, target, ...attack }: StoredAttack): FromAddress["attacks"][number] => ({
  ...attack, target: { ...target, attacks: 0 }, at: at.toISOString(), beganAt: new Date(at.getTime() - MINUTE).toISOString(), asked,
})

function listOf(sample: SampleAttacks, query: (name: string) => string | null, now: Date): Attacks {
  const { begins } = spanOf(periodOf(query("period")), now)
  const [project, tried, search] = [query("project"), query("tried"), (query("search") ?? "").trim().toLowerCase()]
  const inTime = sample.list.filter((a) => a.at.getTime() >= begins && (!project || a.target.project === project))
  const list = inTime.filter((a) => (!tried || a.tried === tried) && (a.address.startsWith(search) || a.target.host.includes(search)))
  const pages = Math.max(1, Math.ceil(list.length / PAGE))
  const page = Math.min(Math.max(1, Number(query("page")) || 1), pages)
  return {
    attacks: list.slice((page - 1) * PAGE, page * PAGE).map(({ asked, ...attack }) => {
      const { asked: _, ...row } = shown({ ...attack, asked })
      return row
    }),
    total: list.length, page, pages, tried: [...new Set(inTime.map((a) => a.tried))].sort(),
  }
}

function fromAddress(sample: SampleAttacks, address: string): Answer {
  const list = sample.list.filter((a) => a.address === address.toLowerCase())
  if (list.length === 0) return refuse(404, "Nothing was seen from this address.")
  const all = list.map(shown)
  return ok({
    address: list[0].address, country: list[0].country, total: all.length, firstAt: all.at(-1)!.beganAt, lastAt: all[0].at, attacks: all.slice(0, PAGE),
  } satisfies FromAddress)
}

/** As the backend answers `/console/security/attacks…` and `/admin/security`. */
export function attacks(
  sample: SampleAttacks, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>,
  knows: (project: string) => boolean, now: Date,
): Answer | null {
  const path = `${method} ${parts.join("/")}`
  if (path === "GET admin/security" || path === "PUT admin/security") {
    if (method === "PUT" && data.wanted !== sample.wanted) Object.assign(sample, { wanted: data.wanted === true, since: now, stopped: false })
    return ok({
      wanted: sample.wanted, state: stateOf(sample, now), seen_at: seenAt(sample, now),
      problem: sample.stopped ? "CrowdSec doesn't answer. It is being started again." : "", version: "1.8.3", router: true,
    } satisfies AttackWatch)
  }
  if (!path.startsWith("GET console/security/attacks")) return null
  const project = query("project")
  if (project && !knows(project)) return refuse(404, "Project not found.")
  if (path === "GET console/security/attacks") return ok(listOf(sample, query, now))
  if (path === "GET console/security/attacks/summary") return ok(summaryOf(sample, query("period"), project, now))
  return parts.length === 5 && parts[3] === "from" ? fromAddress(sample, parts[4]) : null
}
