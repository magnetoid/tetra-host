import type { AiKey, Bucket, StorageCard, TeamAiKey, TeamBucket } from "@/contract/projects"

import { ok, refuse, type Answer } from "./answer"

/** The team's, as in the backend. `project` is null for one made before projects had them. */
export type SampleBucket = Bucket & { project: string | null }
export type SampleKey = AiKey & { project: string | null }
export type SampleReseller = { buckets: SampleBucket[]; aiKeys: SampleKey[] }

const ENDPOINT = "https://sample-account.r2.cloudflarestorage.com"
const PREFIX = "acme"
const BASE_URL = "https://openrouter.ai/api/v1"

export function sampleReseller(): SampleReseller {
  const bucket = (label: string, project: string | null): SampleBucket => ({
    name: bucketName(label), label, endpoint: ENDPOINT, project,
  })
  const key = (hash: string, label: string, limit: number, used: number, project: string | null): SampleKey => ({
    hash, label, limit, used, disabled: false, known: true, project,
  })
  return {
    buckets: [bucket("Menu photos", "harbor-cafe"), bucket("Old uploads", null)],
    aiKeys: [
      key("key-menu", "Menu assistant", 20, 6.4, "harbor-cafe"),
      key("key-experiments", "Experiments", 10, 9.5, null),
    ],
  }
}

/** As the backend names them: R2 names are the platform's, so the team's prefix comes first. */
const bucketName = (label: string) =>
  `${PREFIX}-${label.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "") || `bucket-${Math.random().toString(16).slice(2, 8)}`}`

const viewBucket = ({ project: _project, ...bucket }: SampleBucket): Bucket => bucket
const viewKey = ({ project: _project, ...key }: SampleKey): AiKey => key

/** `GET /storage/buckets` and `GET /ai/keys`, as much of them as the console reads. */
export const teamBuckets = (store: SampleReseller): TeamBucket[] =>
  store.buckets.map(({ name, label, endpoint, project }) => ({ name, display_name: label, endpoint, project: project ?? "" }))
export const teamAiKeys = (store: SampleReseller): TeamAiKey[] =>
  store.aiKeys.map(({ hash, label, limit, used, disabled, project }) => ({
    // Lifetime use is more than this month's, as it is for any key older than a month.
    hash, label, limit, usage: used + 25, usage_monthly: used, unknown: false, disabled, project: project ?? "",
  }))

export const storageCard = (store: SampleReseller, project: string): StorageCard => ({
  buckets: store.buckets.filter((b) => b.project === project).map((b) => b.label),
})

/** `console/projects/{slug}/storage…` and `…/ai-access…`, or null for any other address. */
export function reseller(
  store: SampleReseller & { counter: number },
  project: string,
  method: string,
  parts: string[],
  data: Record<string, unknown>,
  query: (name: string) => string | null,
  isOn: (plugin: string) => boolean,
): Answer | null {
  const [segment, id, action] = parts.slice(3)
  if (segment === "storage") {
    if (!isOn("storage")) return refuse(404, "plugin_disabled")
    return storage(store, project, method, id && decodeURIComponent(id), action, data, query)
  }
  if (segment === "ai-access") {
    if (!isOn("ai")) return refuse(404, "plugin_disabled")
    return aiAccess(store, project, method, id && decodeURIComponent(id), action, data)
  }
  return null
}

function storage(
  store: SampleReseller, project: string, method: string, id: string | undefined, action: string | undefined,
  data: Record<string, unknown>, query: (name: string) => string | null,
): Answer {
  if (!id && method === "GET") {
    return ok({
      buckets: store.buckets.filter((b) => b.project === project).map(viewBucket),
      unlinked: store.buckets.filter((b) => b.project === null).map(viewBucket),
      configured: true,
    })
  }
  if (!id && method === "POST") {
    const label = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, 60)
    if (!label) return refuse(422, "Give the bucket a name.")
    const name = bucketName(label)
    if (store.buckets.some((b) => b.name === name)) return refuse(409, `Bucket '${name}' already exists.`)
    const made: SampleBucket = { name, label, endpoint: ENDPOINT, project }
    store.buckets.push(made)
    return ok({ bucket: viewBucket(made), accessKeyId: `AK${name.length}SAMPLE`, secretAccessKey: `sample-secret-for-${name}` }, 201)
  }
  const found = store.buckets.find((b) => b.name === id)
  if (!found) return refuse(404, "Bucket not found.")
  if (action === "move" && method === "POST") {
    if (found.project !== null && found.project !== project) return refuse(409, "This bucket belongs to another project.")
    found.project = project
    return ok(viewBucket(found))
  }
  if (found.project !== project) return refuse(404, "Bucket not found.")
  if (method === "DELETE") {
    const typed = (query("confirm") ?? "").trim()
    if (typed !== found.label && typed !== found.name) return refuse(422, `Type the bucket's name, ${found.label}, to delete it.`)
    store.buckets.splice(store.buckets.indexOf(found), 1)
    return { status: 204, body: null }
  }
  return refuse(405, "Method not allowed.")
}

function aiAccess(
  store: SampleReseller & { counter: number }, project: string, method: string, id: string | undefined,
  action: string | undefined, data: Record<string, unknown>,
): Answer {
  if (!id && method === "GET") {
    return ok({
      keys: store.aiKeys.filter((k) => k.project === project).map(viewKey),
      unlinked: store.aiKeys.filter((k) => k.project === null).map(viewKey),
      configured: true,
    })
  }
  if (!id && method === "POST") {
    const label = String(data.label ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, 80)
    const limit = Number(data.limit)
    if (!label) return refuse(422, "Give the key a name.")
    if (!(limit > 0)) return refuse(422, "Set a monthly limit above $0.")
    const made: SampleKey = { hash: `key-${++store.counter}`, label, limit, used: 0, disabled: false, known: true, project }
    store.aiKeys.push(made)
    return ok({ key: viewKey(made), secret: `sk-or-v1-sample-${store.counter}`, baseUrl: BASE_URL }, 201)
  }
  const found = store.aiKeys.find((k) => k.hash === id)
  if (!found) return refuse(404, "Key not found.")
  if (action === "move" && method === "POST") {
    if (found.project !== null && found.project !== project) return refuse(409, "This key belongs to another project.")
    found.project = project
    return ok(viewKey(found))
  }
  if (found.project !== project) return refuse(404, "Key not found.")
  if (method === "PATCH") {
    if (data.limit !== undefined && data.limit !== null) {
      const limit = Number(data.limit)
      if (!(limit > 0)) return refuse(422, "Set a monthly limit above $0.")
      if (limit < found.used) return refuse(422, `This key has used $${found.used.toFixed(2)} this month, so the limit can't be lower.`)
      found.limit = limit
    }
    if (typeof data.disabled === "boolean") found.disabled = data.disabled
    return ok(viewKey(found))
  }
  if (method === "DELETE") {
    store.aiKeys.splice(store.aiKeys.indexOf(found), 1)
    return { status: 204, body: null }
  }
  return refuse(405, "Method not allowed.")
}
