import type { KeptFolder, Mount } from "@/contract/volumes"

import { ok, refuse, type Answer } from "./answer"
import { liveVersions } from "./deployments"
import type { Store, StoredProject, StoredService } from "./store"

/** `runs` is the folder where the running version has it. It follows when a version goes live after the change. */
export type StoredVolume = {
  name: string
  path: string
  attached: boolean
  runs: string | null
  holds: boolean
  changed: number
}

const MOST = 10
const SYSTEM = ["/proc", "/sys", "/dev", "/etc", "/bin", "/usr", "/lib"]
const within = (folder: string, other: string) => folder === other || folder.startsWith(`${other}/`)

/** The app's name on the server. Most samples call their app "web". */
export const stackOf = (project: StoredProject, app: StoredService) =>
  [project.slug, app.name, ...(app.env === "production" ? [] : [app.env])].join("-")

function current(project: StoredProject, app: StoredService, now: Date): StoredVolume[] {
  const all = ((project.volumes ??= {})[app.id] ??= [])
  const [live] = liveVersions(project.deployments.filter((d) => d.env === app.env && d.app === app.name), now)
  for (const volume of all) {
    if (!live || live.startedAt.getTime() <= volume.changed) continue
    volume.runs = volume.attached ? volume.path : null
    volume.holds ||= volume.attached
  }
  return all.sort((a, b) => a.name.localeCompare(b.name))
}

/** What `GET /console/projects/{slug}/volumes` says about an app. */
export function volumesOf(project: StoredProject, app: StoredService, now: Date): Answer {
  const stack = stackOf(project, app)
  const preview = project.environments.find((e) => e.slug === app.env)?.kind === "preview"
  const source = preview ? project.services.find((s) => s.kind === "app" && s.name === app.name && s.env === "production") : app
  const kept = source ? current(project, source, now) : []
  const volumes: KeptFolder[] = kept.map((v) => ({
    name: v.name, path: v.path, attached: v.attached, inUse: preview ? v.attached : v.runs === v.path, holdsFiles: !preview && v.holds,
  }))
  const mounts: Mount[] = kept.filter((v) => v.runs).map((v) => (
    { service: "app", type: "volume", name: `${stack}_${v.name}`, destination: v.runs!, readOnly: false }
  ))
  if (project.slug === "field-notes") {
    mounts.push({ service: "app", type: "bind", name: "", destination: "/app/config.json", readOnly: true })
  }
  if (app.origin === "imported") {
    mounts.push({ service: "app", type: "volume", name: `${stack}_storage`, destination: "/var/www/storage", readOnly: false })
  }
  const fromGit = app.origin === "git"
  return ok({ app: app.name, project: stack, note: "", canChange: fromGit && !preview, fromGit, preview, mounts, volumes })
}

function folder(typed: string): string | Answer {
  const parts = typed.trim().split("/").filter(Boolean)
  const path = `/${parts.join("/")}`
  if (!typed.trim().startsWith("/") || !parts.length) return refuse(422, "Enter the whole folder in the app, such as /app/uploads.")
  if (parts.some((p) => p === "." || p === "..") || /[,:$\\]/.test(path)) {
    return refuse(422, "This folder can't be kept. Leave out dots, commas, colons and $.")
  }
  const system = SYSTEM.find((s) => within(path, s))
  return system ? refuse(422, `${system} belongs to the system. Choose a folder of the app.`) : path
}

function overlap(path: string, others: StoredVolume[]): Answer | null {
  const other = others.find((o) => o.attached && (within(path, o.path) || within(o.path, path)))
  return other ? refuse(422, `The volume '${other.name}' already keeps ${other.path}. Choose another folder.`) : null
}

/** `/apps/{project}/volumes`, with the same refusals as the backend. */
export function changeVolumes(
  store: Store, method: string, [, stack, , name]: string[], query: (name: string) => string | null,
  data: Record<string, unknown>, now: Date,
): Answer {
  const at = store.projects.flatMap((p) => p.services.filter((s) => s.kind === "app").map((s) => [p, s] as const))
    .find(([p, s]) => stackOf(p, s) === stack)
  if (!at) return refuse(404, "App not found.")
  const [project, app] = at
  if (app.origin !== "git") return refuse(409, "Deploying from Git isn't available for this app.")
  const all = current(project, app, now)
  const saved = ({ name, path, attached }: StoredVolume) => ({ name, path, attached })
  if (method === "POST") {
    const wanted = String(data.name ?? "")
    if (!/^[a-z0-9][a-z0-9-]{0,29}$/.test(wanted)) {
      return refuse(422, "A volume's name has at most 30 lowercase letters, digits and dashes, and starts with a letter or a digit.")
    }
    const path = folder(String(data.path ?? ""))
    if (typeof path !== "string") return path
    if (all.some((v) => v.name === wanted)) return refuse(409, `This app already has a volume called '${wanted}'.`)
    if (all.length >= MOST) return refuse(409, `An app can have at most ${MOST} volumes.`)
    const refused = overlap(path, all)
    if (refused) return refused
    const made = { name: wanted, path, attached: true, runs: null, holds: false, changed: now.getTime() }
    all.push(made)
    return ok(saved(made), 201)
  }
  const volume = all.find((v) => v.name === name)
  if (!volume) return refuse(404, "Volume not found.")
  if (method === "DELETE") {
    if (query("confirm") !== name) return refuse(422, "Type the name of the volume to delete its files.")
    if (volume.attached) return refuse(409, "Detach the volume first.")
    if (volume.runs) return refuse(409, "The running version still uses it. Deploy first.")
    all.splice(all.indexOf(volume), 1)
    return ok(null, 204)
  }
  const others = all.filter((v) => v !== volume)
  const path = data.path === undefined ? volume.path : folder(String(data.path))
  if (typeof path !== "string") return path
  const attached = typeof data.attached === "boolean" ? data.attached : volume.attached
  const refused = attached ? overlap(path, others) : null
  if (refused) return refused
  Object.assign(volume, { path, attached, changed: now.getTime() })
  return ok(saved(volume))
}
