import type { SsoChange, SsoConfig } from "@/contract/sso"
import type { ActivityEvent, InvitePreview, ProjectToGive, Reach, Team, TeamInvite, TeamMember } from "@/contract/team"

import { ok, refuse, type Answer } from "./answer"

export type SampleTeam = {
  name: string
  slug: string
  members: TeamMember[]
  invites: TeamInvite[]
  sso: SsoConfig
  /** Newest first. */
  events: ActivityEvent[]
}

const NO_SSO: SsoConfig = {
  configured: false, enabled: false, provider_label: "OpenID Connect", issuer: "", client_id: "", has_secret: false,
  allowed_domains: "", default_role: "member", new_people_reach: "chosen",
}

const ALL: Reach = { everything: true, looks_after_mail: false, projects: [] }

const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE

export function sampleTeam(now: Date): SampleTeam {
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString()
  const member = (id: string, full_name: string, email: string, role: string, seen: number, ai_apps = 0): TeamMember => ({
    id, full_name, email, role, is_active: true, last_login_at: ago(seen), created_at: ago(90 * 24 * HOUR), photo: "", ai_apps, reach: ALL,
  })
  const actions: [string, string, string, string, number, string?][] = [
    ["ada@northlight.example", "app.pushes.on", "northlight/harbor-cafe-web", "previews", 12 * MINUTE],
    ["ada@northlight.example", "auth.sign_in", "ada@northlight.example", "password and code, 203.0.113.7", 40 * MINUTE],
    ["ada@northlight.example", "deploy.rollback", "northlight/atlas-docs-api", "", 90 * MINUTE, "Claude Code"],
    ["sam@northlight.example", "domain.add", "harbor-cafe.example", "", 2 * HOUR],
    ["ada@northlight.example", "app.variables.set", "northlight/atlas-docs-api", "SEARCH_URL", 5 * HOUR, "Claude Code"],
    ["jon@northlight.example", "environment.create", "northlight/atlas-docs/staging", "", 26 * HOUR],
    ["sam@northlight.example", "mail.mailbox_add", "hello@harbor-cafe.example", "", 30 * HOUR],
    ["ada@northlight.example", "database.backup", "db-atlas", "", 50 * HOUR],
    ["sam@northlight.example", "plugin.switch_on", "team/uptime", "", 75 * HOUR],
    ["jon@northlight.example", "app.restart", "northlight/field-notes-web", "", 100 * HOUR],
  ]
  for (let i = 0; i < 38; i++) actions.push(["sam@northlight.example", "deploy.succeeded", "northlight/harbor-cafe-web", "", (120 + 6 * i) * HOUR])
  return {
    name: "Northlight Studio",
    slug: "northlight",
    members: [
      member("m-sam", "Sam Reed", "sam@northlight.example", "owner", 5 * MINUTE),
      member("m-ada", "Ada Lind", "ada@northlight.example", "admin", 3 * HOUR, 2),
      member("m-jon", "Jon Park", "jon@northlight.example", "member", 4 * 24 * HOUR),
    ],
    invites: [
      { id: "i-lee", email: "lee@northlight.example", role: "member", status: "pending", created_at: ago(24 * HOUR), expires_at: ago(-13 * 24 * HOUR), reach: ALL },
    ],
    sso: { ...NO_SSO },
    events: actions.map(([actor, action, target, details, ms, through = ""], i) => ({ id: `e${i}`, actor, action, target, details, at: ago(ms), through })),
  }
}

/** The team's own pages, as `/console/activity`, `/console/team` and `/team*` answer them. */
export function team(
  t: SampleTeam, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, never>,
  aboutProject: (slug: string) => ((event: ActivityEvent) => boolean) | null,
  reaches: { toGive: () => ProjectToGive[]; toKeep: (role: string, given: never) => Reach | Answer },
): Answer | null {
  const path = `${method} ${parts.join("/")}`
  if (path === "GET console/activity") {
    const before = query("before")
    const limit = Math.max(1, Math.min(Number(query("limit") ?? 50) || 50, 200))
    const action = query("action") ?? ""
    const project = query("project")
    const about = project ? aboutProject(project) : () => true
    if (!about) return refuse(404, "Project not found.")
    const fitting = t.events.filter((e) => about(e) && (!before || e.at < before) && e.action.startsWith(action))
    return ok({ events: fitting.slice(0, limit), more: fitting.length > limit })
  }
  if (path === "GET console/team") return ok({ name: t.name, slug: t.slug })
  if (path === "PATCH console/team") {
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ")
    if (!name || name.length > 120) return refuse(422, "Enter a name of at most 120 characters.")
    if (name !== t.name) t.events.unshift(event("sam@northlight.example", "team.rename", t.slug, `${t.name} → ${name}`))
    t.name = name
    return ok({ name: t.name, slug: t.slug })
  }
  if (path === "GET team") return ok({ members: t.members, invites: t.invites.filter((i) => i.status === "pending"), projects: reaches.toGive() } satisfies Team)
  if (path === "GET sso") return ok(t.sso)
  if (path === "PUT sso") {
    const { client_secret, ...given } = data as unknown as SsoChange
    if (given.enabled && (!given.issuer || !given.client_id)) return refuse(400, "Issuer and client ID are required to enable SSO.")
    t.sso = { ...given, configured: true, has_secret: t.sso.has_secret || !!client_secret }
    return ok(t.sso)
  }
  if (path === "DELETE sso") {
    t.sso = { ...NO_SSO }
    return ok({ ok: true })
  }
  if (path === "POST team/invites") {
    const email = String(data.email ?? "").trim().toLowerCase()
    const role = String(data.role ?? "member")
    if (!["admin", "member"].includes(role)) return refuse(400, "Role must be 'admin' or 'member'.")
    if (!email.includes("@")) return refuse(400, "A valid email is required.")
    if (t.members.some((m) => m.email === email && m.is_active)) return refuse(409, "That person is already a member of this tenant.")
    const reach = data.reach ? reaches.toKeep(role, data.reach) : ALL
    if ("status" in reach) return reach
    const now = new Date()
    const invite = { id: `i-${t.invites.length + 1}`, email, role, status: "pending", created_at: now.toISOString(), expires_at: new Date(now.getTime() + 14 * 24 * HOUR).toISOString(), reach }
    t.invites = [...t.invites.filter((i) => i.email !== email), invite]
    const token = `sample-${invite.id}`
    return ok({ invite, token, accept_url: `/auth/accept-invite?token=${token}` })
  }
  if (method === "DELETE" && parts[0] === "team" && parts[1] === "invites" && parts.length === 3) {
    const invite = t.invites.find((i) => i.id === parts[2] && i.status === "pending")
    if (!invite) return refuse(404, "Invite not found.")
    invite.status = "revoked"
    return ok({ ok: true })
  }
  if (parts[0] === "team" && parts[1] === "members" && parts.length >= 3) {
    const member = t.members.find((m) => m.id === parts[2] && m.is_active)
    if (!member) return refuse(404, "Member not found.")
    const owners = t.members.filter((m) => m.role === "owner" && m.is_active).length
    if (method === "POST" && parts[3] === "role") {
      const role = String(data.role ?? "")
      if (!["owner", "admin", "member"].includes(role)) return refuse(400, "Role must be 'owner', 'admin' or 'member'.")
      if (member.role === "owner" && role !== "owner" && owners <= 1) return refuse(400, "An account must keep at least one owner.")
      member.role = role
      member.reach = ALL
      return ok(member)
    }
    if (method === "DELETE" && parts[3] === "ai-apps") {
      const disconnected = member.ai_apps
      member.ai_apps = 0
      return ok({ disconnected })
    }
    if (method === "DELETE" && parts.length === 3) {
      if (member.email === "sam@northlight.example") return refuse(400, "You cannot remove yourself.")
      if (member.role === "owner" && owners <= 1) return refuse(400, "An account must keep at least one owner.")
      // Like the real one: kept, but can't sign in.
      member.is_active = false
      return ok(member)
    }
  }
  return null
}

/** Invitations and new accounts, which nobody is signed in for. */
export function newcomers(
  t: SampleTeam, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, never>,
): Answer | null {
  const path = `${method} ${parts.join("/")}`
  const invited = (token: unknown) => t.invites.find((i) => `sample-${i.id}` === token && i.status === "pending")
  if (path === "GET auth/invite") {
    const invite = invited(query("token"))
    if (!invite) return refuse(404, "Invite is invalid or expired.")
    return ok({ tenant_name: t.name, email: invite.email, role: invite.role } satisfies InvitePreview)
  }
  if (path === "POST auth/accept-invite") {
    const invite = invited(data.token)
    if (!invite) return refuse(404, "This invite link is invalid or has expired.")
    const now = new Date().toISOString()
    invite.status = "accepted"
    t.members.push({
      id: `m-${invite.id}`, email: invite.email, full_name: String(data.full_name), role: invite.role,
      is_active: true, last_login_at: now, created_at: now, photo: "", ai_apps: 0, reach: invite.reach,
    })
    return ok({ token: "sample" })
  }
  if (path === "POST auth/signup") return ok({ token: "sample" })
  return null
}

function event(actor: string, action: string, target: string, details: string): ActivityEvent {
  return { id: crypto.randomUUID(), actor, action, target, details, at: new Date().toISOString(), through: "" }
}
