/** What platform admins see and change. Field names are the backend's. */

/** One entry of `GET /tenants`. */
export type TeamState = "pending" | "active" | "suspended" | "rejected"
/** `POST /tenants/{slug}/{change}`. */
export type TeamChange = "approve" | "reject" | "suspend" | "reactivate"
export type PlatformTeam = {
  id: string
  name: string
  slug: string
  is_active: boolean
  status: TeamState
  /** Empty when it has no plan. */
  plan_key: string
}

/** `PUT /tenants/{slug}/plan`. A 409 means the team has more than the plan allows; `even_if_over` changes it anyway. */
export type TeamPlanInput = { plan_key: string; even_if_over: boolean }

/** `team` is a name, empty when the event has no team or the team is gone. */
export type AuditEvent = { actor_email: string; action: string; target: string; details: string; created_at: string; team: string; through: string }
/** `GET /audit`, newest first. `total` counts everything that fits the filter. */
export type AuditPage = { events: AuditEvent[]; total: number; limit: number; offset: number }

/** `GET /admin/overview`. */
export type PlatformOverview = {
  tenant_status: { active: number; pending: number; suspended: number; rejected: number; total: number }
  totals: { tenants: number; admins: number; apps: number; databases: number; plans: number }
  committed_resources: { cpu_millicores: number; mem_mb: number; disk_mb: number }
  revenue: { resale_total_usd: number; margin_total_usd: number; resale_30d_usd: number; charges: number }
  ai: { credit_float_usd: number; spend_30d_usd: number; requests_30d: number }
  pending_tenants: PlatformTeam[]
  recent_events: AuditEvent[]
}

/** `GET /status`: what answers right now. */
export type Health = {
  overall: string
  updated_at: string
  components: { name: string; status: "operational" | "degraded" | "down"; detail: string }[]
}

/** `GET /admin`: the people of the platform's own team, and the providers it is connected to. */
export type StaffMember = { id: string; email: string; full_name: string; is_active: boolean; role: string }
export type Staff = {
  admins: StaffMember[]
  providers: { name: string; status: "connected" | "not_configured"; detail: string }[]
}
