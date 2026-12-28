import type { AppTemplate } from "@/contract/templates"

import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"

/** Twelve, in four categories. */
export const CATALOG: AppTemplate[] = [
  { slug: "directus", name: "Directus", description: "Turns a database into an editing app and an API.", category: "Publishing", tags: [], logo: "directus.svg", port: "8055" },
  { slug: "gatus", name: "Gatus", description: "A status page fed by health checks.", category: "Monitoring", tags: [], logo: "", port: "8080" },
  { slug: "ghost", name: "Ghost", description: "A publishing platform for a blog or a newsletter.", category: "Publishing", tags: [], logo: "ghost.svg", port: "2368" },
  { slug: "grafana", name: "Grafana", description: "Charts and dashboards for your metrics.", category: "Monitoring", tags: [], logo: "grafana.svg", port: "3000" },
  { slug: "n8n", name: "n8n", description: "Connects your apps and automates the work between them.", category: "Automation", tags: [], logo: "n8n.png", port: "5678" },
  { slug: "node-red", name: "Node-RED", description: "Wires devices and services together in the browser.", category: "Automation", tags: [], logo: "", port: "1880" },
  { slug: "plausible", name: "Plausible", description: "Simple visitor counts for your sites.", category: "Analytics", tags: [], logo: "", port: "8000" },
  { slug: "strapi", name: "Strapi", description: "A headless content system for your own front end.", category: "Publishing", tags: [], logo: "strapi.svg", port: "1337" },
  { slug: "umami", name: "Umami", description: "Visitor counts and events without cookies.", category: "Analytics", tags: [], logo: "umami.svg", port: "3000" },
  { slug: "uptime-kuma", name: "Uptime Kuma", description: "Checks that your sites answer and tells you when they don't.", category: "Monitoring", tags: [], logo: "uptime-kuma.svg", port: "3001" },
  { slug: "windmill", name: "Windmill", description: "Runs scripts and flows on a schedule or by hand.", category: "Automation", tags: [], logo: "", port: "8000" },
  { slug: "wordpress", name: "WordPress", description: "The most used way to make a website or a blog.", category: "Publishing", tags: [], logo: "wordpress.svg", port: "80" },
]

/** A name another team has. The sample says it is taken without saying by whom, as the backend does. */
const SOMEONE_ELSES = "shared"

const clean = (name: string) => name.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^[-_]+|[-_]+$/g, "") || "app"

/** `/apps/catalog` and `/apps/install`. */
export function templates(store: Store, method: string, parts: string[], data: Record<string, unknown>): Answer {
  const at = `${method} ${parts.join("/")}`
  if (at === "GET apps/catalog") return ok(CATALOG)
  if (at !== "POST apps/install") return refuse(404, "Not found.")
  const template = CATALOG.find((t) => t.slug === data.slug)
  if (!template) return refuse(404, "Template not found.")
  const name = clean(String(data.name || template.slug))
  if (name.endsWith("_domains")) return refuse(422, "A name can't end in _domains. Choose another name.")
  const own = store.projects.some((p) => p.services.some((s) => s.kind === "app" && s.name === name))
  if (own) return refuse(409, `App '${name}' is already installed.`)
  if (name === SOMEONE_ELSES) return refuse(409, `The name '${name}' is taken. Choose another name.`)
  const [slug, env] = String(data.environment_id ?? "").split(":")
  const project = store.projects.find((p) => p.slug === slug)
  const environment = project?.environments.find((e) => e.slug === env)
  if (!project || !environment || environment.kind === "preview") return refuse(404, "Environment not found.")
  project.services.push({
    id: `${env}-${name}`, kind: "app", name, detail: `${template.name} from a template`, origin: "template", env,
    state: "running", everRan: true,
  })
  project.mainApp ??= name
  const domain = data.domain ? String(data.domain) : ""
  return ok({ ok: true, message: `${template.name} is installed as ${name}.`, project: name, domain })
}
