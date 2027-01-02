import type { Role } from "@/contract/plugins"
import type { ProjectAccess } from "@/contract/projects"
import type { ProjectToGive, Reach, ReachChanged } from "@/contract/team"

import { ok, refuse, type Answer } from "./answer"
import { projectMail } from "./mail"
import rules from "./reach-rules.json"
import type { Store, StoredProject } from "./store"

const ONLY_GIVEN = "You can use only the projects you were given."
export const EVERYTHING: Reach = { everything: true, looks_after_mail: false, projects: [] }

const signedIn = (store: Store) => store.team.members.find((m) => m.id === store.account.member)

export const reachOf = (store: Store): Reach => signedIn(store)?.reach ?? EVERYTHING

/** Null for a project that the signed-in person wasn't given. */
export function accessTo(store: Store, slug: string): ProjectAccess | null {
  const reach = reachOf(store)
  if (reach.everything) return "all"
  const given = reach.projects.find((p) => p.project === slug)
  if (!given) return null
  return given.look && given.mail ? "look_and_mail" : given.look ? "look" : "mail"
}

/** The mail domains of a project. */
function mailIn(store: Store, project: StoredProject): string[] {
  const { domains } = projectMail(store, project, "GET", [])!.body as { domains: { name: string }[] }
  return domains.map((d) => d.name)
}

/** What the backend's rules refuse somebody who was given only some projects. Null when they may ask. */
export function refusalFor(store: Store, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>): Answer | null {
  const reach = reachOf(store)
  if (reach.everything) return null
  const found = Object.entries(rules).find(([operation]) => {
    const [verb, path] = operation.split(" ")
    const names = path.split("/").filter(Boolean)
    return verb === method && names.length === parts.length && names.every((n, i) => n.startsWith("{") || n === parts[i])
  })
  if (!found) return refuse(403, ONLY_GIVEN)
  const [operation, { need, by }] = found
  if (need === "own" || need === "filtered") return null
  const named = (name: string) => parts[operation.split(" ")[1].split("/").filter(Boolean).indexOf(`{${name}}`)]
  if (by === "slug") {
    const access = accessTo(store, named("slug"))
    if (!access) return refuse(404, "Project not found.")
    return need === "any" || access.split("_and_").includes(need) ? null : refuse(403, ONLY_GIVEN)
  }
  if (need === "look") return null
  const domain = by === "query_domain" ? query("domain") : by === "domain" ? named("domain")
    : by ? named(by).split("@")[1] : String(data.domain ?? String(data.address ?? "").split("@")[1] ?? "")
  const theirs = store.mail.domains.filter((d) => reach.projects.some((p) => p.mail && p.project === d.project)).map((d) => d.name)
  // Held mail and forwards are named by a number, which the sample doesn't look up.
  return (!by && !domain) || theirs.includes((domain ?? "").toLowerCase()) ? null : refuse(404, "Mail domain not found.")
}

export const projectsToGive = (store: Store): ProjectToGive[] =>
  store.projects.map((p) => ({ project: p.slug, name: p.name, mail: mailIn(store, p) }))
    .sort((a, b) => a.name.localeCompare(b.name))

export type Given = { everything: boolean; looks_after_mail?: boolean; projects?: { project: string; look?: boolean; mail?: boolean }[] }

/** What is kept of an owner's choice, or why it can't be. */
export function toKeep(store: Store, role: Role | string, given: Given): Reach | Answer {
  if (given.everything) return { ...EVERYTHING, looks_after_mail: !!given.looks_after_mail }
  if (role !== "member") return refuse(409, "Admins and owners reach everything.")
  const projects: Reach["projects"] = []
  for (const { project: slug, look = false, mail = false } of given.projects ?? []) {
    const project = store.projects.find((p) => p.slug === slug)
    if (!project) return refuse(404, "Project not found.")
    const domains = mailIn(store, project)
    if (mail && domains.length === 0) return refuse(409, "Put the mail domain into the project first.")
    if (mail) store.mail.domains.filter((d) => domains.includes(d.name)).forEach((d) => (d.project = slug))
    if (look || mail) projects.push({ project: slug, name: project.name, look, mail })
  }
  return { everything: false, looks_after_mail: false, projects: projects.sort((a, b) => a.name.localeCompare(b.name)) }
}

/** `PUT /team/members/{id}/reach`, or null for another address. */
export function giveReach(store: Store, method: string, parts: string[], data: unknown): Answer | null {
  if (method !== "PUT" || parts.length !== 4 || parts[0] !== "team" || parts[1] !== "members" || parts[3] !== "reach") return null
  const member = store.team.members.find((m) => m.id === parts[2] && m.is_active)
  if (!member) return refuse(404, "Member not found.")
  const kept = toKeep(store, member.role, data as Given)
  if ("status" in kept) return kept
  member.reach = kept
  return ok({ member, pushes_off: [], pushes_unknown: [], notices_off: [], notices_unknown: [] } satisfies ReachChanged)
}

/** Signs Jon in, who looks at some projects and looks after the mail of some, for tests. */
export function signInLimited(store: Store): void {
  const jon = store.team.members.find((m) => m.id === "m-jon")!
  const northlight = store.mail.domains.find((d) => d.name === "northlight.example")!
  northlight.project = "field-notes"
  jon.reach = toKeep(store, "member", { everything: false, projects: [
    { project: "harbor-cafe", look: true, mail: true }, { project: "atlas-docs", look: true }, { project: "field-notes", mail: true },
  ] }) as Reach
  Object.assign(store.account, { member: jon.id, role: "member", name: jon.full_name, email: jon.email })
}
