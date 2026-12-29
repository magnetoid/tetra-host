import { PERIODS, type AnalyticsPeriod } from "./analytics"

/** What `/usage` answers: the team's use against its plan. A limit of 0 is no limit, except for apps and mail, where it allows none. */
export type Usage = {
  plan_key: string
  plan_name: string
  apps_used: number
  apps_limit: number
  cpu_millicores_used: number
  cpu_millicores_limit: number
  mem_mb_used: number
  mem_mb_limit: number
  disk_mb_used: number
  disk_mb_limit: number
  domains_used: number
  domains_limit: number
  /** Null when the mail server didn't answer. */
  mailboxes_used: number | null
  mailboxes_limit: number
  mail_storage_mb_used: number | null
  mail_storage_mb_limit: number
  /** What the plan stops at the limit. The rest is shown so you can see it coming. */
  enforced: string[]
}

/** One entry of `GET /plans`. */
export type Plan = {
  id: string
  key: string
  name: string
  description: string
  price_cents: number
  currency: string
  max_apps: number
  max_domains: number
  max_mailboxes: number
  mail_storage_mb: number
  cpu_millicores: number
  mem_mb: number
  disk_mb: number
  is_archived: boolean
  /** New teams start on it, so it can't be archived. */
  is_default: boolean
  sort_order: number
}
/** `POST /plans`. `PATCH /plans/{id}` takes the same without `key`. */
export type PlanInput = Omit<Plan, "id" | "is_archived" | "is_default">

/** One entry of `GET /billing/credits/overview`, for every team. */
export type TeamCredit = { tenant_id: string; tenant_name: string; tenant_slug: string; balance_usd: number; spend_30d_usd: number; requests_30d: number }

export const USAGE_PERIODS = PERIODS.filter((p) => p.value !== "90d")

export const usagePeriodOf = (raw: string | undefined | null): AnalyticsPeriod =>
  USAGE_PERIODS.find((p) => p.value === raw)?.value ?? "7d"

/** Of each hour or day. Null where it wasn't measured. */
type Series = (number | null)[]

export type ServiceUse = {
  name: string
  /** Its name on the server, which no other has. */
  ref: string
  kind: "app" | "database"
  environment: string
  memory: number | null
  memoryMost: number | null
  cpu: number | null
  disk: number | null
  /** Null for a database: it has no visitors. */
  traffic: number | null
}

/**
 * `GET /console/projects/{slug}/cards/usage`: the last 24 hours of the services that a project lists, or of one app.
 * `total` is null for a single service, and a number in it as soon as it isn't known of one of them.
 */
export type UseCard = { services: ServiceUse[]; total: Record<"memory" | "cpu" | "disk" | "traffic", number | null> | null }

/** The sums of its services, those that use the most memory first. */
export type ProjectUse = {
  slug: string
  name: string
  memory: number | null
  cpu: number | null
  disk: number | null
  traffic: number | null
  services: ServiceUse[]
}

/**
 * What `/console/usage` and, for platform admins, `/admin/usage/{slug}` answer: what was really used. Memory, disk and
 * traffic are in bytes, the processor in thousandths of one, AI in millionths of a dollar. Null is unknown, never 0.
 * The same shape as `app/modules/billing/measured.py`.
 */
export type MeasuredUse = {
  period: AnalyticsPeriod
  dates: string[]
  memory: { average: number | null; most: number | null; by: Series }
  cpu: { average: number | null; by: Series }
  /** `missing`: how many services weren't measured yet. `by` is empty for a day: the disk is measured once a day. */
  disk: { now: number | null; missing: number; by: Series }
  traffic: { total: number | null; by: Series }
  ai: { total: number | null; by: Series }
  projects: ProjectUse[]
  /** What was used by apps that are gone since. */
  removed: { memory: number | null; cpu: number | null; traffic: number | null } | null
}
