import type { AccountDetail, AccountInvite, AccountPerson, AccountRow, OwnerLink } from "@/contract/accounts"
import type { PlatformTeam } from "@/contract/platform"
import type { Deployment, ProjectSummary } from "@/contract/projects"

import { ok, refuse, type Answer } from "./answer"
import { mailReady } from "./panel-mail"
import { liveApps, type SamplePlatform } from "./platform"
import type { Store } from "./store"

/** What the sample knows of other accounts. The signed-in person's own is worked out from the rest of the store. */
export type SampleAccounts = {
  people: Record<string, AccountPerson[]>
  invites: Record<string, AccountInvite[]>
  projects: Record<string, ProjectSummary[]>
}

const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

export function sampleAccounts(now: Date): SampleAccounts {
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString()
  const person = (id: string, name: string, email: string, role: string, seen: number | null, second_step = false): AccountPerson => ({
    id, name, email, role, second_step, last_sign_in: seen === null ? null : ago(seen),
  })
  const version = (id: string, status: Deployment["status"], days: number, message: string): Deployment => ({
    id, app: "site", kind: "deployment", status, message, author: "Ana Marin", branch: "main", commit: `${id}9d51c7e204b`,
    createdAt: ago(days * DAY), liveAt: status === "ready" ? ago(days * DAY) : null, seconds: 48, steps: [], log: "", failure: null,
    canRollBack: false,
  })
  return {
    people: {
      "harbor-cafe": [
        person("p-ana", "Ana Marin", "ana@harborcafe.example", "owner", 2 * DAY, true),
        person("p-max", "Max Cole", "max@harborcafe.example", "member", 9 * DAY),
      ],
      "field-notes": [person("p-ivy", "Ivy Brook", "ivy@fieldnotes.example", "owner", null)],
      "old-mill": [person("p-tom", "Tom Weller", "tom@oldmill.example", "owner", 40 * DAY)],
      "tin-drum": [person("p-rue", "Rue Ashby", "rue@tindrum.example", "owner", 60 * DAY)],
    },
    invites: {
      "paper-kite": [{ id: "i-noa", email: "noa@paperkite.example", role: "owner", expires_at: ago(-6 * DAY) }],
    },
    projects: {
      "harbor-cafe": [{
        slug: "website", name: "Website", address: "harborcafe.example", state: "live",
        deployments: [version("d2", "error", 1, "Add the winter menu"), version("d1", "ready", 12, "New opening hours")],
        mainApp: "site", busy: null, problems: [{
          service: "site", kind: "app", ref: "site", main: true, what: "Build failed", at: ago(DAY), deployment: "d2", still: ago(12 * DAY),
        }], access: "all",
      }],
    },
  }
}

const PANELS_OWN = "This is the panel's own account, so it can't get an owner."
const TAKEN = "That email already belongs to somebody in another account."

function peopleOf(store: Store, slug: string): AccountPerson[] {
  if (slug !== store.team.slug) return store.platform.accounts.people[slug] ?? []
  return store.team.members.filter((m) => m.is_active).map((m) => ({
    id: m.id, name: m.full_name, email: m.email, role: m.role, last_sign_in: m.last_login_at,
    second_step: m.email === store.account.email && store.account.twoFactor === "on",
  }))
}

function row(store: Store, team: PlatformTeam, projects: ProjectSummary[]): AccountRow {
  const people = peopleOf(store, team.slug)
  return {
    slug: team.slug, name: team.name, status: team.status, plan_key: team.plan_key, is_platform: team.slug === store.platform.own,
    owners: people.filter((p) => p.role === "owner").map(({ name, email }) => ({ name, email })),
    people: people.length, projects: projects.length,
    last_sign_in: people.map((p) => p.last_sign_in).filter((at) => at !== null).sort().at(-1) ?? null,
  }
}

function detail(store: Store, team: PlatformTeam, projects: ProjectSummary[]): AccountDetail {
  const { platform } = store
  const own = team.slug === store.team.slug
  const plan = platform.plans.find((p) => p.key === team.plan_key) ?? platform.plans.find((p) => p.is_default)
  const limits = team.slug === platform.own ? undefined : plan
  return {
    ...row(store, team, projects),
    plan_name: plan?.name ?? "",
    team: peopleOf(store, team.slug),
    invites: own
      ? store.team.invites.filter((i) => i.status === "pending").map(({ id, email, role, expires_at }) => ({ id, email, role, expires_at }))
      : platform.accounts.invites[team.slug] ?? [],
    use: {
      apps: own ? liveApps(store) : projects.length, apps_limit: limits?.max_apps ?? null,
      domains: own ? store.zones.length : projects.length, domains_limit: limits?.max_domains ?? null,
      mailboxes: own ? store.mail.mailboxes.length : 0, mailboxes_limit: limits?.max_mailboxes ?? null,
    },
    project_list: projects,
  }
}

function linkFor(platform: SamplePlatform, slug: string, email: string, now: Date, emailed: boolean): OwnerLink {
  const expires_at = new Date(now.getTime() + 14 * DAY).toISOString()
  const before = platform.accounts.invites[slug] ?? []
  platform.accounts.invites[slug] = [...before.filter((i) => i.email !== email), { id: crypto.randomUUID(), email, role: "owner", expires_at }]
  return { email, accept_url: `/auth/accept-invite?token=sample-${slug}`, expires_at, emailed }
}

/** `/admin/accounts` and what is under it. `ownProjects`: those of the signed-in person's team. */
export function accounts(
  store: Store, method: string, parts: string[], paged: <T>(all: T[]) => T[], data: Record<string, unknown>, now: Date,
  note: (action: string, target: string, details?: string) => void, ownProjects: () => ProjectSummary[],
): Answer | null {
  const { platform } = store
  const path = `${method} ${parts.slice(2).join("/")}`.trim()
  const projectsOf = (slug: string) => (slug === store.team.slug ? ownProjects() : platform.accounts.projects[slug] ?? [])
  const wanted = (email: unknown) => String(email ?? "").trim().toLowerCase()
  const isEmail = (email: string) => /^[^@\s]+@[^@\s]+$/.test(email)
  const homeOf = (email: string) => platform.teams.find((t) => peopleOf(store, t.slug).some((p) => p.email === email))

  if (path === "GET") {
    const sorted = [...platform.teams].sort((a, b) =>
      Number(b.status === "pending") - Number(a.status === "pending") || a.name.toLowerCase().localeCompare(b.name.toLowerCase()))
    return ok(paged(sorted).map((t) => row(store, t, projectsOf(t.slug))))
  }
  if (path === "POST") {
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ")
    if (!name || name.length > 120) return refuse(422, "Enter a name of at most 120 characters.")
    const key = String(data.plan_key ?? "")
    const plan = platform.plans.find((p) => (key ? p.key === key : p.is_default))
    if (key && !plan) return refuse(422, `There is no plan with the key ${key}.`)
    if (plan?.is_archived) return refuse(422, `${plan.name} is archived. Choose another plan.`)
    const email = wanted(data.owner_email)
    if (!isEmail(email)) return refuse(422, "Enter the owner's email address.")
    if (homeOf(email)) return refuse(409, TAKEN)
    const short = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "account"
    let slug = short
    for (let n = 2; platform.teams.some((t) => t.slug === slug); n++) slug = `${short}-${n}`
    const team: PlatformTeam = { id: `t-${slug}`, slug, name, is_active: true, status: "active", plan_key: plan?.key ?? "" }
    platform.teams.push(team)
    note("account.create", slug, name)
    note("team.invite", email, "owner")
    return ok({ account: row(store, team, []), link: linkFor(platform, slug, email, now, mailReady(store)) }, 201)
  }

  const team = platform.teams.find((t) => t.slug === parts[2])
  if (!team) return refuse(404, "There is no account here.")
  if (method === "GET" && parts.length === 3) return ok(detail(store, team, projectsOf(team.slug)))
  if (method === "POST" && parts.length === 4 && parts[3] === "owner-link") {
    if (team.slug === platform.own) return refuse(422, PANELS_OWN)
    if (team.status === "rejected") return refuse(422, "This account was rejected, so it can't get an owner.")
    const email = wanted(data.email)
    if (!isEmail(email)) return refuse(422, "Enter the owner's email address.")
    const home = homeOf(email)
    if (home === team) return refuse(409, "They are in this account already. Make them an owner in the list of people.")
    if (home) return refuse(409, TAKEN)
    note("team.invite", email, "owner")
    return ok(linkFor(platform, team.slug, email, now, mailReady(store)), 201)
  }
  if (method === "DELETE" && parts.length === 5 && parts[3] === "invites") {
    const all = platform.accounts.invites[team.slug] ?? []
    const invite = all.find((i) => i.id === parts[4])
    if (!invite) return refuse(404, "Invite not found.")
    platform.accounts.invites[team.slug] = all.filter((i) => i !== invite)
    note("team.invite_cancel", invite.email)
    return ok({ ok: true })
  }
  if (method === "POST" && parts.length === 6 && parts[3] === "people" && parts[5] === "role") {
    const people = peopleOf(store, team.slug)
    const person = people.find((p) => p.id === parts[4])
    if (!person) return refuse(404, "Member not found.")
    const role = String(data.role ?? "")
    if (!["owner", "admin", "member"].includes(role)) return refuse(400, "Role must be 'owner', 'admin' or 'member'.")
    if (role === "owner" && team.slug === platform.own) return refuse(422, PANELS_OWN)
    if (person.role === "owner" && role !== "owner" && people.filter((p) => p.role === "owner").length <= 1) {
      return refuse(400, "An account must keep at least one owner.")
    }
    const kept = store.team.slug === team.slug ? store.team.members.find((m) => m.id === person.id) : person
    if (kept) kept.role = role
    note("team.role", person.email, role)
    return ok({ ...person, role })
  }
  return null
}
