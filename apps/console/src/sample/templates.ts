import type { MarketplaceApp, MarketplaceEntry, MarketplaceKind, MarketplaceList, PopularApp, PopularApps } from "@/contract/templates"

import { ok, refuse, type Answer } from "./answer"
import { viewDeployment } from "./deployments"
import { newProject } from "./new-project"
import type { Store } from "./store"

/** Twelve, in four categories. */
export const APPS: MarketplaceEntry[] = [
  { id: "directus", name: "Directus", description: "Turns a database into an editing app and an API.", category: "Websites", tags: [], logo: "directus.svg", popular: false },
  { id: "gatus", name: "Gatus", description: "A status page fed by health checks.", category: "Monitoring", tags: [], logo: "", popular: false },
  { id: "ghost", name: "Ghost", description: "A publishing platform for a blog or a newsletter.", category: "Websites", tags: [], logo: "ghost.svg", popular: true },
  { id: "grafana", name: "Grafana", description: "Charts and dashboards for your metrics.", category: "Monitoring", tags: [], logo: "grafana.svg", popular: false },
  { id: "n8n", name: "n8n", description: "Connects your apps and automates the work between them.", category: "Automation", tags: [], logo: "n8n.png", popular: true },
  { id: "node-red", name: "Node-RED", description: "Wires devices and services together in the browser.", category: "Automation", tags: [], logo: "", popular: false },
  { id: "plausible", name: "Plausible", description: "Simple visitor counts for your sites.", category: "Analytics", tags: [], logo: "", popular: false },
  { id: "strapi", name: "Strapi", description: "A headless content system for your own front end.", category: "Websites", tags: [], logo: "strapi.svg", popular: false },
  { id: "umami", name: "Umami", description: "Visitor counts and events without cookies.", category: "Analytics", tags: [], logo: "umami.svg", popular: false },
  { id: "uptime-kuma", name: "Uptime Kuma", description: "Checks that your sites answer and tells you when they don't.", category: "Monitoring", tags: [], logo: "uptime-kuma.svg", popular: false },
  { id: "windmill", name: "Windmill", description: "Runs scripts and flows on a schedule or by hand.", category: "Automation", tags: [], logo: "", popular: false },
  { id: "wordpress", name: "WordPress", description: "The most used way to make a website or a blog.", category: "Websites", tags: [], logo: "wordpress.svg", popular: true },
]

const NEWEST = (name: string, image: string) => ({ name, image, version: "" })
const MEMORY_MB = 512

function kindsOf(app: MarketplaceEntry): MarketplaceKind[] {
  const own = NEWEST(app.name, `${app.id}:latest`)
  const kind = (slug: string, label: string, parts: MarketplaceKind["parts"], ports: MarketplaceKind["ports"] = []): MarketplaceKind =>
    ({ slug, label, recommended: false, parts, memory_mb: MEMORY_MB * parts.length, ports })
  const kinds = app.id === "wordpress"
    ? [
        kind("wordpress-with-mariadb", "With MariaDB", [own, { name: "MariaDB", image: "mariadb:11", version: "11" }]),
        kind("wordpress-with-mysql", "With MySQL", [own, { name: "MySQL", image: "mysql:8", version: "8" }]),
        kind("wordpress-without-database", "With a database of your own", [own]),
      ]
    : [kind(app.id, "", [own], app.id === "node-red" ? [{ server: 1883, app: 1883, protocol: "tcp" }] : [])]
  return kinds.map((k, i) => ({ ...k, recommended: i === 0 }))
}

/** Repository, stars, stars of the last day, and the app of ours that it is or a description. */
const ON_GITHUB: [string, number, number | null, string][] = [
  ["n8n-io/n8n", 216_187, 320, "n8n"],
  ["louislam/uptime-kuma", 96_144, 41, "uptime-kuma"],
  ["grafana/grafana", 78_702, 18, "grafana"],
  ["TryGhost/Ghost", 54_210, 9, "ghost"],
  ["example/photo-box", 40_609, 112, "Keeps the family's photos and finds who is on them."],
  ["example/home-page", 34_359, null, "A start page with all your services on it."],
  ["example/team-chat", 21_480, -2, ""],
]

function popular(hidden: Set<string>, now: Date): PopularApps {
  const top = ON_GITHUB.filter(([repo]) => !hidden.has(repo)).map(([repo, stars, gained, about]): PopularApp => {
    const app = APPS.find((a) => a.id === about)
    return {
      repo, stars, gained, name: app?.name ?? repo.split("/")[1], description: app?.description ?? about,
      app: app?.id ?? null, category: app?.category ?? "", logo: app?.logo ?? "",
    }
  })
  const today = top.filter((a) => (a.gained ?? 0) > 0).sort((a, b) => (b.gained ?? 0) - (a.gained ?? 0))
  return { counted_at: new Date(now.getTime() - 5 * 3_600_000).toISOString(), today, top, hidden: ON_GITHUB.map(([repo]) => repo).filter((repo) => hidden.has(repo)) }
}

/** `/marketplace/popular` and `/marketplace/popular/hidden`. */
function popularAnswer(store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date): Answer {
  if (method === "GET" && parts.length === 2) return ok(popular(store.hiddenRepos, now))
  if (method !== "PUT" || parts.length !== 3 || parts[2] !== "hidden") return refuse(404, "Not found.")
  const repo = ON_GITHUB.find(([name]) => name.toLowerCase() === String(data.repo).toLowerCase())?.[0]
  if (!repo) return refuse(404, "This project isn't in the list.")
  if (data.hidden) store.hiddenRepos.add(repo)
  else store.hiddenRepos.delete(repo)
  return ok({ ok: true, message: data.hidden ? "Hidden for everybody." : "Shown again." })
}

/** `/marketplace`, `/marketplace/{id}`, and what is popular. */
export function marketplace(store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date): Answer {
  if (parts[1] === "popular") return popularAnswer(store, method, parts, data, now)
  if (method !== "GET" || parts.length > 2) return refuse(404, "Not found.")
  if (parts.length === 1) return ok({ categories: ["Websites", "Automation", "Analytics", "Monitoring"], apps: APPS } satisfies MarketplaceList)
  const app = APPS.find((a) => a.id === parts[1])
  if (!app) return refuse(404, "This app isn't in the marketplace.")
  return ok({
    ...app, documentation: `https://${app.id}.example/docs`, source: "Coolify, Apache 2.0", kinds: kindsOf(app),
  } satisfies MarketplaceApp)
}

/** A name another team has. The sample says it is taken without saying by whom, as the backend does. */
const SOMEONE_ELSES = "shared"
/** An app of this name fails its check, to see what that looks like. */
const FAILS = "never-starts"

const clean = (name: string) => name.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^[-_]+|[-_]+$/g, "") || "app"

/** `/apps/install`. */
export function install(store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date, author: string): Answer {
  const at = `${method} ${parts.join("/")}`
  if (at !== "POST apps/install") return refuse(404, "Not found.")
  const template = APPS.find((a) => kindsOf(a).some((k) => k.slug === data.slug))
  if (!template) return refuse(404, "Template not found.")
  const name = clean(String(data.name || data.slug))
  if (name.endsWith("_domains")) return refuse(422, "A name can't end in _domains. Choose another name.")
  const home = store.projects.find((p) => p.services.some((s) => s.kind === "app" && s.name === name))
  const [last] = home?.deployments.filter((d) => d.app === name && d.installs).map((d) => viewDeployment(d, [], now)) ?? []
  if (last?.status === "building") return refuse(409, `${name} is being installed. Try again when that is done.`)
  if (home && last?.status !== "error") return refuse(409, `App '${name}' is already installed.`)
  if (name === SOMEONE_ELSES) return refuse(409, `The name '${name}' is taken. Choose another name.`)
  const made = data.new_project == null ? null : newProject(String(data.new_project).trim())
  if (made && !made.name) return refuse(422, "Enter a name of at most 120 characters.")
  if (made && store.projects.some((p) => p.slug === made.slug)) return refuse(409, `A project named '${made.slug}' already exists.`)
  const [slug, env] = made ? [made.slug, "production"] : String(data.environment_id ?? "").split(":")
  const project = made ?? store.projects.find((p) => p.slug === slug)
  const environment = project?.environments.find((e) => e.slug === env)
  if (!project || !environment || environment.kind === "preview") return refuse(404, "Environment not found.")
  if (made) store.projects.push(made)
  // What was tried under this name before goes, with its place.
  if (home) {
    home.services = home.services.filter((s) => s.name !== name)
    home.deployments = home.deployments.filter((d) => d.app !== name)
  }
  const deployment = `d${++store.counter}`
  project.deployments.push({
    id: deployment, env, app: name, kind: "deployment", message: "Installed from the marketplace", author,
    branch: "", commit: "", startedAt: now, cancelledAt: null, outcome: name === FAILS ? "install_error" : "ready",
    timing: { code: 3, build: 2, health: 3 }, installs: template.name,
  })
  project.services.push({
    id: `${env}-${name}`, kind: "app", name, detail: `${template.name} from a template`, origin: "template", env,
    state: "running", everRan: true,
  })
  project.mainApp ??= name
  const domain = data.domain ? String(data.domain) : ""
  return ok({
    ok: true, message: "The installation has begun.", project: name, domain, placed_in: made?.slug ?? "",
    deployment_id: deployment, environment_id: `${slug}:${env}`,
  })
}
