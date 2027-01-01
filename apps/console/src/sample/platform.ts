import type { AuditEvent, AuditPage, Health, PlatformOverview, PlatformTeam, Staff, TeamChange, TeamState } from "@/contract/platform"
import type { ProjectSummary } from "@/contract/projects"
import type { Plan, TeamCredit } from "@/contract/usage"

import { accounts, sampleAccounts, type SampleAccounts } from "./accounts"
import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"
import { teamsUse } from "./usage"

export type SamplePlatform = {
  teams: PlatformTeam[]
  /** The slug of the panel's own account, which can't be suspended. None in the sample. */
  own: string
  accounts: SampleAccounts
  plans: Plan[]
  credit: Record<string, Omit<TeamCredit, "tenant_id" | "tenant_name" | "tenant_slug">>
  /** Changes made as a platform admin. They belong to no team. */
  events: AuditEvent[]
}

const MINUTE = 60 * 1000
const DAY = 24 * 60 * MINUTE
const STAFF = "sam@northlight.example"
/** What the backend sets aside for each app of a plan. */
const PER_APP = { cpu_millicores: 500, mem_mb: 512 }

const NEXT: Record<TeamChange, { from: TeamState; to: TeamState }> = {
  approve: { from: "pending", to: "active" },
  reject: { from: "pending", to: "rejected" },
  suspend: { from: "active", to: "suspended" },
  reactivate: { from: "suspended", to: "active" },
}

export function samplePlatform(now: Date): SamplePlatform {
  const team = (slug: string, name: string, status: TeamState, plan_key: string): PlatformTeam => ({
    id: `t-${slug}`, name, slug, is_active: true, status, plan_key,
  })
  const event = (action: string, target: string, ago: number): AuditEvent => ({
    actor_email: STAFF, action, target, details: "", created_at: new Date(now.getTime() - ago).toISOString(), team: "", through: "",
  })
  return {
    own: "",
    accounts: sampleAccounts(now),
    teams: [
      team("northlight", "Northlight Studio", "active", "pro"),
      team("harbor-cafe", "Harbor Cafe", "active", "starter"),
      team("field-notes", "Field Notes", "pending", "starter"),
      team("paper-kite", "Paper Kite", "pending", ""),
      team("old-mill", "Old Mill", "suspended", "starter"),
      team("tin-drum", "Tin Drum", "rejected", ""),
    ],
    plans: [
      {
        id: "p-starter", key: "starter", name: "Starter", description: "One small site", price_cents: 900, currency: "usd",
        max_apps: 3, max_domains: 5, max_mailboxes: 5, mail_storage_mb: 5120,
        cpu_millicores: 2500, mem_mb: 3072, disk_mb: 10240, is_archived: false, is_default: true, sort_order: 10,
      },
      {
        id: "p-pro", key: "pro", name: "Pro", description: "Several sites and mail", price_cents: 2900, currency: "usd",
        max_apps: 10, max_domains: 25, max_mailboxes: 25, mail_storage_mb: 25600,
        cpu_millicores: 5000, mem_mb: 8192, disk_mb: 51200, is_archived: false, is_default: false, sort_order: 20,
      },
      {
        id: "p-legacy", key: "legacy", name: "Legacy", description: "", price_cents: 500, currency: "usd",
        max_apps: 1, max_domains: 1, max_mailboxes: 0, mail_storage_mb: 0,
        cpu_millicores: 500, mem_mb: 512, disk_mb: 2048, is_archived: true, is_default: false, sort_order: 30,
      },
    ],
    credit: {
      "t-northlight": { balance_usd: 42.5, spend_30d_usd: 17.25, requests_30d: 1280 },
      "t-old-mill": { balance_usd: 3.1, spend_30d_usd: 0, requests_30d: 0 },
    },
    events: [event("tenant.approve", "harbor-cafe", 5 * MINUTE), event("tenant.suspend", "old-mill", 3 * DAY)],
  }
}

/** What counts against a plan's apps. */
export const liveApps = (store: Store) =>
  store.projects.reduce((n, p) => n + p.services.filter((s) => s.kind === "app" && s.env === "production").length, 0)

/** Everybody's events, newest first. */
function auditEvents(store: Store, action: string, actor: string, account: string): AuditEvent[] {
  const ofTeam = store.team.events.map((e): AuditEvent => ({
    actor_email: e.actor, action: e.action, target: e.target, details: e.details, created_at: e.at, team: store.team.name, through: e.through,
  }))
  const holds = (text: string, part: string) => text.toLowerCase().includes(part.trim().toLowerCase())
  return [...store.platform.events, ...ofTeam]
    .filter((e) => holds(e.action, action) && holds(e.actor_email, actor) && (!account || holds(e.team, account)))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
}

/** The same as the backend's file, which Python's csv writes. An apostrophe keeps a spreadsheet from running a cell. */
function auditCsv(events: AuditEvent[]): string {
  const columns = ["created_at", "actor_email", "action", "target", "details", "team"] as const
  const plain = (text: string) => (/^[=+\-@\t\r]/.test(text) ? `'${text}` : text)
  const cell = (text: string) => (/[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text)
  return [columns.join(","), ...events.map((e) => columns.map((c) => cell(plain(e[c]))).join(","))].map((line) => `${line}\r\n`).join("")
}

function credits(p: SamplePlatform): TeamCredit[] {
  const none = { balance_usd: 0, spend_30d_usd: 0, requests_30d: 0 }
  return p.teams
    .map((t) => ({ tenant_id: t.id, tenant_name: t.name, tenant_slug: t.slug, ...(p.credit[t.id] ?? none) }))
    .sort((a, b) => b.spend_30d_usd - a.spend_30d_usd)
}

function overview(store: Store): PlatformOverview {
  const { teams, plans } = store.platform
  const count = (status: TeamState) => teams.filter((t) => t.status === status).length
  const sum = (key: "balance_usd" | "spend_30d_usd" | "requests_30d") =>
    credits(store.platform).reduce((n, row) => n + row[key], 0)
  return {
    tenant_status: {
      active: count("active"), pending: count("pending"), suspended: count("suspended"), rejected: count("rejected"),
      total: teams.length,
    },
    totals: { tenants: teams.length, admins: 9, apps: 14, databases: 4, plans: plans.filter((p) => !p.is_archived).length },
    committed_resources: { cpu_millicores: 9000, mem_mb: 18432, disk_mb: 92160 },
    revenue: { resale_total_usd: 0, margin_total_usd: 0, resale_30d_usd: 0, charges: 0 },
    ai: { credit_float_usd: sum("balance_usd"), spend_30d_usd: sum("spend_30d_usd"), requests_30d: sum("requests_30d") },
    pending_tenants: teams.filter((t) => t.status === "pending"),
    recent_events: auditEvents(store, "", "", "").slice(0, 10),
  }
}

/** The backend's words when a plan can't hold its own apps. */
function tooSmall(plan: Plan): string | null {
  const apps = plan.max_apps === 1 ? "1 app needs" : `${plan.max_apps} apps need`
  const [cpu, mem] = [plan.max_apps * PER_APP.cpu_millicores, plan.max_apps * PER_APP.mem_mb]
  if (cpu > plan.cpu_millicores) return `${apps} ${cpu / 1000} vCPU, and this plan has ${plan.cpu_millicores / 1000}.`
  if (mem > plan.mem_mb) return `${apps} ${mem} MB of memory, and this plan has ${plan.mem_mb} MB.`
  return null
}

/** Platform admins' pages, except for Plugins. `usageOn`: whether Usage is on for the platform. */
export function platform(
  store: Store, method: string, parts: string[], query: (name: string) => string | null,
  data: Record<string, unknown>, now: Date, usageOn: boolean, ownProjects: () => ProjectSummary[],
): Answer | null {
  const p = store.platform
  const path = `${method} ${parts.join("/")}`
  const note = (action: string, target: string, details = "") => p.events.push({
    actor_email: store.account.email, action, target, details, created_at: now.toISOString(), team: "", through: "",
  })
  const paged = <T,>(all: T[]) => {
    const offset = Number(query("offset") ?? 0)
    return all.slice(offset, offset + Number(query("limit") ?? 500))
  }

  if (path === "GET admin/overview") return ok(overview(store))
  if (parts[0] === "admin" && parts[1] === "accounts") return accounts(store, method, parts, paged, data, now, note, ownProjects)
  if (method === "GET" && parts[0] === "admin" && parts[1] === "usage" && parts.length === 3) {
    if (!usageOn) return refuse(404, "plugin_disabled")
    if (!p.teams.some((t) => t.slug === parts[2])) return refuse(404, "Account not found.")
    return ok(teamsUse(store, parts[2], query("period"), now))
  }
  if (path === "GET admin") {
    return ok({
      admins: [
        { id: "m-sam", email: store.account.email, full_name: store.account.name, is_active: true, role: "platform_admin" },
        { id: "m-ada", email: "ada@northlight.example", full_name: "Ada Lind", is_active: true, role: "admin" },
      ],
      providers: [
        { name: "Mailcow", status: "connected", detail: "https://mail.example" },
        { name: "Cloudflare", status: "not_configured", detail: "Missing API token" },
      ],
    } satisfies Staff)
  }
  if (path === "GET status") {
    return ok({
      overall: "degraded",
      updated_at: now.toISOString(),
      components: [
        { name: "Control plane API", status: "operational", detail: "Responding" },
        { name: "Applications", status: "operational", detail: "Reachable" },
        { name: "DNS", status: "operational", detail: "Reachable" },
        { name: "AI gateway", status: "degraded", detail: "No answer in 10 seconds" },
      ],
    } satisfies Health)
  }
  if (path === "GET audit") {
    const limit = Math.max(1, Math.min(Number(query("limit") ?? 50) || 1, 200))
    const offset = Math.max(0, Number(query("offset") ?? 0) || 0)
    const events = auditEvents(store, query("action") ?? "", query("actor") ?? "", query("account") ?? "")
    return ok({ events: events.slice(offset, offset + limit), total: events.length, limit, offset } satisfies AuditPage)
  }

  if (path === "GET audit/export.csv") return ok(auditCsv(auditEvents(store, query("action") ?? "", query("actor") ?? "", query("account") ?? "")))

  if (path === "GET tenants") return ok(paged(p.teams))
  if (method === "POST" && parts[0] === "tenants" && parts.length === 3 && Object.hasOwn(NEXT, parts[2])) {
    const change = parts[2] as TeamChange
    const team = p.teams.find((t) => t.slug === parts[1])
    if (!team) return refuse(404, "Tenant not found.")
    if (team.status !== NEXT[change].from) return refuse(409, `Cannot ${change} a tenant in status '${team.status}'.`)
    team.status = NEXT[change].to
    note(`tenant.${change}`, team.slug)
    return ok(team)
  }

  if (method === "PUT" && parts[0] === "tenants" && parts.length === 3 && parts[2] === "plan") {
    if (!usageOn) return refuse(404, "plugin_disabled")
    const team = p.teams.find((t) => t.slug === parts[1])
    if (!team) return refuse(404, "Team not found.")
    const plan = p.plans.find((one) => one.key === data.plan_key)
    if (!plan) return refuse(422, `There is no plan with the key ${data.plan_key}.`)
    if (plan.key === team.plan_key) return ok(team)
    if (team.status === "rejected") return refuse(422, "This team was rejected, so its plan can't be changed.")
    if (plan.is_archived) return refuse(422, `${plan.name} is archived. Choose another plan.`)
    // Only this team has anything in the sample.
    const apps = team.slug === store.team.slug ? liveApps(store) : 0
    const mailboxes = team.slug === store.team.slug ? store.mail.mailboxes.length : 0
    const over = [
      apps > plan.max_apps && `${apps} ${apps === 1 ? "app" : "apps"} (${plan.max_apps} allowed)`,
      mailboxes > plan.max_mailboxes && `${mailboxes} ${mailboxes === 1 ? "mailbox" : "mailboxes"} (${plan.max_mailboxes} allowed)`,
    ].filter(Boolean)
    if (over.length && !data.even_if_over) {
      return refuse(409, `${team.name} has more than ${plan.name} allows: ${over.join(", ")}. It would keep them, but couldn't add more.`)
    }
    note("tenant.plan", team.slug, `${team.plan_key || "no plan"} to ${plan.key}${over.length ? ", over its limits" : ""}`)
    team.plan_key = plan.key
    return ok(team)
  }

  const billing = path === "GET billing/credits/overview" || path === "POST billing/credits"
  if (parts[0] !== "plans" && !billing) return null
  if (!usageOn) return refuse(404, "plugin_disabled")

  if (path === "GET billing/credits/overview") return ok(paged(credits(p)))
  if (path === "POST billing/credits") {
    const [id, amount] = [String(data.tenant_id), Number(data.amount_usd)]
    if (!(amount > 0)) return refuse(422, "Input should be greater than 0")
    const before = p.credit[id] ?? { balance_usd: 0, spend_30d_usd: 0, requests_30d: 0 }
    p.credit[id] = { ...before, balance_usd: before.balance_usd + amount }
    note("credit.add", p.teams.find((t) => t.id === id)?.slug ?? id, `$${amount.toFixed(2)}`)
    return ok({ balance_usd: p.credit[id].balance_usd, transactions: [] })
  }

  if (path === "GET plans") {
    const all = query("include_archived") === "true"
    return ok(p.plans.filter((plan) => all || !plan.is_archived).sort((a, b) => a.sort_order - b.sort_order))
  }
  if (path === "POST plans") {
    const plan = { ...data, id: `p-${++store.counter}`, is_archived: false, is_default: false } as Plan
    if (p.plans.some((other) => other.key === plan.key)) return refuse(422, `There is already a plan with the key ${plan.key}.`)
    const problem = tooSmall(plan)
    if (problem) return refuse(422, problem)
    p.plans.push(plan)
    note("plan.create", plan.key)
    return ok(plan)
  }
  const plan = p.plans.find((one) => one.id === parts[1])
  if (method === "PATCH" && parts.length === 2) {
    if (!plan) return refuse(404, "Plan not found.")
    const changed = { ...plan, ...data } as Plan
    const problem = tooSmall(changed)
    if (problem) return refuse(422, problem)
    note("plan.update", plan.key)
    return ok(Object.assign(plan, changed))
  }
  if (method === "POST" && parts.length === 3 && parts[2] === "archive") {
    if (!plan) return refuse(404, "Plan not found.")
    if (plan.is_default) return refuse(409, "New teams start on this plan, so it can't be archived.")
    plan.is_archived = true
    note("plan.archive", plan.key)
    return ok(plan)
  }
  return null
}
