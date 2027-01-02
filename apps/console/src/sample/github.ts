import type { AppOnGitHub, GitHubOfTeam, GitHubRepositories, GitHubSetup, ToGitHub } from "@/contract/github"

import { ok, refuse, type Answer } from "./answer"
import { isPluginOn } from "./resolve"
import type { Store, StoredProject } from "./store"

type Repository = { id: number; name: string; private: boolean; defaultBranch: string; pushedAt: string }
type Link = { repositoryId: number; pushes: boolean; previews: boolean }

export type SampleGitHub = {
  madeAt: string | null
  connectedAt: string | null
  /** What there is at the sample's GitHub. */
  repositories: Repository[]
  /** By app, as `project:app`. */
  links: Map<string, Link>
  /** The page that the trip to GitHub was started from. */
  cameFrom?: string
}

const ACCOUNT = "northlight"
const PAGE = 30
const DAY = 24 * 60 * 60 * 1000

export function sampleGitHub(now: Date): SampleGitHub {
  const repository = (id: number, name: string, days: number, isPrivate = true): Repository => ({
    id, name: `${ACCOUNT}/${name}`, private: isPrivate, defaultBranch: "main", pushedAt: new Date(now.getTime() - days * DAY).toISOString(),
  })
  return {
    madeAt: null, connectedAt: null, links: new Map(),
    repositories: [
      repository(1, "harbor-cafe", 0), repository(2, "booking-calendar", 2), repository(3, "press-kit", 9, false),
      ...Array.from({ length: 32 }, (_, i) => repository(10 + i, `client-site-${String(i + 1).padStart(2, "0")}`, 20 + i, i % 3 > 0)),
    ],
  }
}

const isOn = (store: Store) => isPluginOn(store, "github")
/** The sample has no GitHub to go to, so the browser comes back at once. */
const trip = (to: string): Answer => ok({ address: `/auth/github/${to}?code=sample&state=sample`, manifest: "" } satisfies ToGitHub)
const appsOf = (github: SampleGitHub, id: number) =>
  [...github.links].filter(([, link]) => link.repositoryId === id).map(([key]) => key.slice(key.indexOf(":") + 1))

/** What it says about itself, its connections and the repositories. `add` makes an app from an address. */
export function github(
  store: Store, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>, now: Date,
  add: (project: StoredProject | null, from: { name: string; repository: string; branch: string }, env: string) => Answer,
): Answer | null {
  const path = `${method} ${parts.join("/")}`
  const sample = store.github
  if (parts[0] === "admin" && parts[1] === "github") {
    if (store.offEverywhere.has("github")) return refuse(404, "plugin_disabled")
    if (path === "GET admin/github") return ok(setupOf(store))
    if (path === "POST admin/github/setup") {
      if (sample.madeAt && data.replace !== true) return refuse(409, "GitHub is set up already.")
      return trip("setup")
    }
    if (path === "POST admin/github/setup/finish") {
      if (data.state !== "sample") return refuse(400, "Start again.")
      Object.assign(sample, { madeAt: now.toISOString(), connectedAt: null })
      return ok(setupOf(store))
    }
  }
  if (parts[0] !== "github") return null
  if (!isOn(store)) return refuse(404, "plugin_disabled")
  if (path === "GET github") return ok(ofTeam(store))
  if (!sample.madeAt) return refuse(409, "A platform admin has to set up GitHub first.")
  if (path === "POST github/connect") {
    sample.cameFrom = String(data.backTo ?? "")
    return trip("callback")
  }
  if (path === "POST github/connect/finish") {
    if (data.state !== "sample") return refuse(400, "Start again.")
    sample.connectedAt ??= now.toISOString()
    return ok({ backTo: sample.cameFrom ?? "", install: "", nothing: false })
  }
  if (path === "GET github/repositories") {
    const words = (query("search") ?? "").toLowerCase().split(/\s+/).filter(Boolean)
    const found = sample.connectedAt ? sample.repositories.filter((r) => words.every((word) => r.name.toLowerCase().includes(word))) : []
    const page = Number(query("page") ?? 1)
    return ok({
      repositories: found.slice((page - 1) * PAGE, page * PAGE).map((r) => ({ ...r, fresh: true, apps: appsOf(sample, r.id) })),
      total: found.length, page, pages: Math.max(1, Math.ceil(found.length / PAGE)),
    } satisfies GitHubRepositories)
  }
  if (method === "DELETE" && parts[1] === "connections" && parts.length === 3) {
    if (!sample.connectedAt || parts[2] !== ACCOUNT) return refuse(404, "This connection no longer exists.")
    sample.connectedAt = null
    return ok(null, 204)
  }
  if (path === "POST github/apps") {
    const repository = sample.connectedAt && sample.repositories.find((r) => r.id === data.repositoryId)
    if (!repository) return refuse(404, "Your team's connection doesn't have this repository.")
    const project = data.project ? store.projects.find((p) => p.slug === data.project) : null
    if (project === undefined) return refuse(404, "Project not found.")
    const made = add(
      project, { name: String(data.name ?? ""), repository: `https://github.com/${repository.name}`, branch: String(data.branch || repository.defaultBranch) },
      String(data.environment ?? "production"),
    )
    if (made.status < 400) {
      const { slug, app } = made.body as { slug: string; app: string }
      const link = { repositoryId: repository.id, pushes: data.pushes !== false, previews: data.previews === true }
      sample.links.set(`${slug}:${app}`, link)
      sayConnected(store.projects.find((p) => p.slug === slug)!, app)
    }
    return made
  }
  return refuse(404, "Not found.")
}

/** One app's Git settings: whether it is read through the connection, and what a push does. */
export function appOnGitHub(store: Store, project: StoredProject, method: string, app: string, data: Record<string, unknown>): Answer {
  if (!isOn(store)) return refuse(404, "plugin_disabled")
  const sample = store.github
  const git = project.settings[`git:${app}`]
  if (!git) return refuse(404, "Only an app from Git can use the GitHub connection.")
  const key = `${project.slug}:${app}`
  const name = /github\.com[/:]([^/\s]+\/[^/\s]+?)(\.git)?$/.exec(git.repository ?? "")?.[1] ?? ""
  const reachable = sample.connectedAt ? sample.repositories.find((r) => r.name === name) : undefined
  let oldWebhooks: string[] = []
  if (method === "PUT") {
    const now = sample.links.get(key)
    if (!now && !reachable) return refuse(404, "Your team's connection doesn't have this repository.")
    if (!now && git.pushUrl) oldWebhooks = [git.pushUrl]
    sample.links.set(key, { repositoryId: now?.repositoryId ?? reachable!.id, pushes: data.pushes === true, previews: data.previews === true })
    sayConnected(project, app)
  }
  if (method === "DELETE") {
    sample.links.delete(key)
    Object.assign(git, { pushes: "no", pushUrl: "" })
  }
  const link = sample.links.get(key)
  return ok({
    ready: sample.madeAt !== null, linked: link !== undefined,
    repository: link ? sample.repositories.find((r) => r.id === link.repositoryId)!.name : name,
    problem: link && !sample.connectedAt ? "Your team isn't connected with GitHub any more. Connect it again to deploy this app." : "",
    note: "", pushes: link?.pushes ?? false, previews: link?.previews ?? false,
    canLink: !link && reachable ? { fresh: true } : null, oldWebhooks,
  } satisfies AppOnGitHub)
}

function sayConnected(project: StoredProject, app: string) {
  Object.assign(project.settings[`git:${app}`], { pushes: "connected", pushUrl: "" })
}

function setupOf(store: Store): GitHubSetup {
  const { madeAt, connectedAt, links } = store.github
  return {
    ready: madeAt !== null, problem: "", name: madeAt ? "Northlight Hosting" : "", owner: madeAt ? ACCOUNT : "",
    address: madeAt ? "https://github.com/apps/northlight-hosting" : "", madeAt, heardAt: null, broken: false, moved: false,
    teams: connectedAt ? 1 : 0, apps: links.size,
  }
}

function ofTeam(store: Store): GitHubOfTeam {
  const { madeAt, connectedAt, links, repositories } = store.github
  return {
    ready: madeAt !== null,
    connections: connectedAt ? [{
      id: ACCOUNT, account: ACCOUNT, connectedBy: store.account.email, githubLogin: "ada-north", connectedAt, suspended: false,
      repositories: repositories.length, leftOut: 2, apps: [...links.keys()].map((key) => key.slice(key.indexOf(":") + 1)),
    }] : [],
  }
}
