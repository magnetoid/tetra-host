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
  mailboxes_used: number
  mailboxes_limit: number
  mail_storage_mb_used: number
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
